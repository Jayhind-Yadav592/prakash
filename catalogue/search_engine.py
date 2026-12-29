"""
Smart Multilingual Medical Search Engine & Symptom Thesaurus
Provides intelligent query parsing, stop-word removal, and semantic symptom-to-medicine mapping
supporting English, Hindi (Devanagari), Hinglish, and colloquial healthcare queries.
"""

import hashlib
import re
import unicodedata
from types import SimpleNamespace
from django.conf import settings
from django.core.cache import cache
from .models import (
    CategoryImage,
    HealthCategory,
    HealthCondition,
    Manufacturer,
    Medicine,
    get_catalog_cache_version,
)

# Per-worker L1 in-process cache keyed on (catalog_cache_ver, MEDIA_ROOT) for <1ms search execution
_WORKER_SEARCH_INDEX = {}

# Common filler and stop words in Hindi (Devanagari & Romanized), Hinglish, and English
STOP_WORDS = {
    # Hinglish & Romanized stop words
    'ki', 'ka', 'ke', 'ko', 'me', 'mein', 'se', 'par', 'aur', 'ya', 'hai', 'he', 'tha',
    'wali', 'wala', 'wale', 'bhi', 'keliye', 'ke_liye', 'liye', 'kuch', 'koi', 'chahiye',
    'batao', 'dikhao', 'dawa', 'dawai', 'dawae', 'dawaiya', 'dawayen', 'goli', 'tablet',
    'tablets', 'capsule', 'capsules', 'syrup', 'injection', 'cream', 'gel', 'ointment',
    'drop', 'drops', 'medicine', 'medicines', 'drug', 'drugs', 'med', 'meds', 'ilaj',
    'upchar', 'bimaari', 'bimari', 'samadhaan', 'sahi', 'best', 'top', 'good',
    
    # Devanagari Hindi stop words
    'की', 'का', 'के', 'को', 'में', 'से', 'पर', 'और', 'या', 'है', 'था', 'थी', 'थे',
    'वाली', 'वाला', 'वाले', 'भी', 'केलिए', 'के_लिए', 'लिए', 'कुछ', 'कोई', 'चाहिए',
    'बताओ', 'दिखाओ', 'दवा', 'दवाई', 'दवाएं', 'दवाइयां', 'गोली', 'टैबलेट', 'कैप्सूल',
    'सिरप', 'इंजेक्शन', 'क्रीम', 'जेल', 'ड्रॉप', 'इलाज', 'उपचार', 'बीमारी', 'बीमारियां',
    'समाधान', 'सही', 'सबसे', 'अच्छी', 'अच्छा',

    # English stop words
    'for', 'in', 'of', 'and', 'or', 'the', 'a', 'an', 'to', 'with', 'by', 'cure',
    'treatment', 'relief', 'help', 'take', 'need', 'give', 'use', 'used', 'effective'
}

# Rich Medical Thesaurus: Maps colloquial symptom phrases to medical indications & therapeutic categories
MEDICAL_THESAURUS = [
    # --- STOMACH PAIN, ABDOMINAL CRAMPS & GASTRO / पेट दर्द ---
    {
        'triggers': [
            'pet dard', 'pet me dard', 'stomach pain', 'stomach ache', 'abdominal pain',
            'pet kharab', 'belly pain', 'cramping', 'stomach cramp', 'stomach problem',
            'पेट दर्द', 'पेट में दर्द', 'मरोड़', 'पेट खराब', 'पेट की खराबी', 'पेट दर्द की दवा'
        ],
        'keywords': [
            'pain relief', 'stomach', 'abdominal', 'gastric', 'gastro', 'antacid',
            'digestion', 'peptic', 'cramp', 'spasm', 'acid reflux', 'gerd', 'pain', 'analgesic'
        ]
    },
    # --- ACIDITY, GAS & HEARTBURN / गैस, एसिडिटी, बदहजमी ---
    {
        'triggers': [
            'gas', 'acidity', 'acid reflux', 'heartburn', 'gerd', 'badhazmi', 'khatti dakar',
            'seene me jalan', 'jalan', 'pet me jalan', 'indigestion', 'bloating', 'gastric problem',
            'gas acidity', 'gas ki dawa',
            'गैस', 'एसिडिटी', 'बदहजमी', 'खट्टी डकार', 'जलन', 'सीने में जलन', 'पेट में जलन', 'गैस की दवा'
        ],
        'keywords': [
            'pain relief', 'antacid', 'gastric', 'gastro', 'acid', 'acid reflux', 'stomach',
            'gerd', 'heartburn', 'indigestion', 'pantothenic', 'panadol', 'aleve'
        ]
    },
    # --- HEADACHE & MIGRAINE / सर दर्द ---
    {
        'triggers': [
            'sir dard', 'sar dard', 'headache', 'migraine', 'matha dard', 'aadhakapaali',
            'aadha sishi', 'head pain', 'tension headache',
            'सर दर्द', 'सिर दर्द', 'माइग्रेन', 'माथा दर्द', 'सिर का दर्द', 'सर का दर्द', 'सर दर्द की दवा'
        ],
        'keywords': [
            'headache', 'migraine', 'saridon', 'aspirin', 'paracetamol', 'panadol',
            'naprosyn', 'aleve', 'motrin', 'celebrex', 'tramadol', 'pain relief', 'analgesic'
        ]
    },
    # --- FEVER / बुखार ---
    {
        'triggers': [
            'bukhar', 'fever', 'pyrexia', 'tap', 'jwar', 'taap', 'hararat', 'badan garm',
            'बुखार', 'ज्वर', 'ताप', 'हरारत', 'बुखार की दवा'
        ],
        'keywords': [
            'fever', 'pyrexia', 'paracetamol', 'panadol', 'acetaminophen', 'dolo',
            'calpol', 'crocin', 'saridon', 'pain relief', 'antipyretic'
        ]
    },
    # --- COUGH, SORE THROAT & RESPIRATORY / खांसी, गले में दर्द ---
    {
        'triggers': [
            'khansi', 'cough', 'cough syrup', 'sukhi khansi', 'balgam', 'gale me kharash',
            'gale me dard', 'sore throat', 'throat pain', 'gala kharab',
            'खांसी', 'कफ', 'गले में खराश', 'गले में दर्द', 'बलगम', 'सूखी खांसी', 'खांसी की दवा'
        ],
        'keywords': [
            'cough', 'throat', 'pharyngitis', 'bronchitis', 'respiratory', 'cold', 'flu',
            'cough syrup', 'asthma', 'allegra', 'advair', 'ventolin', 'singulair',
            'antihistamine', 'respiratory health'
        ]
    },
    # --- COLD, FLU & RUNNY NOSE / सर्दी, जुकाम, छींक ---
    {
        'triggers': [
            'sardi', 'jukham', 'cold', 'flu', 'runny nose', 'naak behna', 'chheenk',
            'sneezing', 'nazla', 'band naak',
            'सर्दी', 'जुकाम', 'छींक', 'नाक बहना', 'नजला', 'सर्दी जुकाम', 'जुकाम की दवा'
        ],
        'keywords': [
            'cold', 'flu', 'coryza', 'rhinitis', 'allergy', 'sneezing', 'runny nose',
            'allegra', 'zyrtec', 'claritin', 'antihistamine', 'allergy medicine', 'respiratory'
        ]
    },
    # --- BODY PAIN, JOINT PAIN & ARTHRITIS / बदन दर्द, जोड़ों का दर्द ---
    {
        'triggers': [
            'badan dard', 'body pain', 'jodo ka dard', 'joint pain', 'kamar dard', 'back pain',
            'ghutne ka dard', 'knee pain', 'muscle pain', 'manspeshi dard', 'arthritis', 'gathiya',
            'swelling', 'sujan', 'dard', 'painkiller', 'pain killer',
            'दर्द', 'बदन दर्द', 'जोड़ों का दर्द', 'कमर दर्द', 'गठिया', 'सूजन', 'जोड़ों में दर्द', 'दर्द की दवा'
        ],
        'keywords': [
            'pain relief', 'analgesic', 'pain', 'arthritis', 'joint pain', 'back pain',
            'celebrex', 'naprosyn', 'aleve', 'aspirin', 'motrin', 'tramadol', 'panadol',
            'co codamol', 'inflammation'
        ]
    },
    # --- DIABETES & BLOOD SUGAR / शुगर, मधुमेह ---
    {
        'triggers': [
            'sugar', 'diabetes', 'madhumeh', 'blood sugar', 'high sugar', 'glucose', 'shugar',
            'शुगर', 'मधुमेह', 'डायबिटीज', 'ब्लड शुगर', 'शुगर की दवा'
        ],
        'keywords': [
            'diabetes', 'sugar', 'glucose', 'metformin', 'insulin', 'januvia',
            'glucophage', 'actos', 'glycemia', 'pancreas'
        ]
    },
    # --- BLOOD PRESSURE & HYPERTENSION / बीपी, ब्लड प्रेशर ---
    {
        'triggers': [
            'bp', 'blood pressure', 'high bp', 'low bp', 'hypertension', 'raktchap', 'uccha raktchap',
            'रक्तचाप', 'हाई बीपी', 'ब्लड प्रेशर', 'उच्च रक्तचाप', 'बीपी की दवा'
        ],
        'keywords': [
            'blood pressure', 'hypertension', 'blood pressure medicine', 'amlodipine',
            'lisinopril', 'losartan', 'atenolol', 'metoprolol', 'catapres',
            'cardiovascular', 'heart health'
        ]
    },
    # --- HEART HEALTH & CHOLESTEROL / दिल की बीमारी, कोलेस्ट्रॉल ---
    {
        'triggers': [
            'heart', 'dil', 'heart attack', 'chest pain', 'seene me dard', 'cholesterol', 'charbi',
            'triglyceride', 'heart health',
            'दिल', 'हार्ट', 'कोलेस्ट्रॉल', 'सीने में दर्द', 'हार्ट अटैक'
        ],
        'keywords': [
            'heart health', 'cardiology', 'angina', 'cholesterol', 'lipitor',
            'crestor', 'zocor', 'pravachol', 'amlodipine', 'aspirin', 'cardiovascular', 'statin'
        ]
    },
    # --- ASTHMA & BREATHING ISSUES / दमा, सांस फूलना ---
    {
        'triggers': [
            'asthma', 'dama', 'swas', 'sans phulna', 'saans lene me dikkat', 'breathless',
            'inhaler', 'wheezing', 'दमा', 'अस्थमा', 'सांस फूलना', 'सांस की तकलीफ'
        ],
        'keywords': [
            'asthma', 'asthma medicine', 'respiratory', 'inhaler', 'advair',
            'ventolin', 'proair', 'symbicort', 'singulair', 'bronchial', 'lungs', 'respiratory health'
        ]
    },
    # --- VOMITING & NAUSEA / उल्टी, जी मिचलाना ---
    {
        'triggers': [
            'ulti', 'vomiting', 'nausea', 'jee machlana', 'matli', 'dast ulti',
            'उल्टी', 'जी मिचलाना', 'मतली', 'उल्टी की दवा'
        ],
        'keywords': [
            'vomiting', 'nausea', 'antiemetic', 'motion sickness', 'ondansetron',
            'domperidone', 'gastric'
        ]
    },
    # --- LOOSE MOTION & DIARRHEA / दस्त, पेट खराब ---
    {
        'triggers': [
            'dast', 'loose motion', 'diarrhea', 'dehydration',
            'दस्त', 'लूज मोशन', 'डायरिया', 'दस्त की दवा'
        ],
        'keywords': [
            'diarrhea', 'loose motion', 'dehydration', 'gastro', 'ors', 'loperamide',
            'electrolytes', 'stomach'
        ]
    },
    # --- CONSTIPATION / कब्ज ---
    {
        'triggers': [
            'kabz', 'constipation', 'pet saaf', 'shoch me dikkat',
            'कब्ज', 'पेट साफ', 'कब्ज की दवा'
        ],
        'keywords': [
            'constipation', 'laxative', 'stool softener', 'dulcolax', 'senna',
            'fiber', 'gastro'
        ]
    },
    # --- ALLERGY, ITCHING & SKIN / खुजली, दाद, एलर्जी ---
    {
        'triggers': [
            'khujli', 'skin allergy', 'daadh', 'rashes', 'allergy', 'pimples', 'daane',
            'itching', 'fungal', 'daan', 'tvacha',
            'खुजली', 'दाद', 'एलर्जी', 'त्वचा', 'दाने', 'खाज', 'खुजली की दवा'
        ],
        'keywords': [
            'allergy', 'allergy medicine', 'skin', 'itching', 'urticaria', 'hives',
            'eczema', 'dermatology', 'allegra', 'zyrtec', 'claritin', 'antihistamine', 'antifungal'
        ]
    },
    # --- SLEEP, DEPRESSION & ANXIETY / नींद, तनाव, डिप्रेशन ---
    {
        'triggers': [
            'neend', 'sleep', 'insomnia', 'depression', 'stress', 'tanav', 'chinta',
            'ghabrahat', 'anxiety', 'mood', 'bechaini',
            'नींद', 'तनाव', 'डिप्रेशन', 'चिंता', 'घबराहट', 'बेचैनी', 'नींद की दवा'
        ],
        'keywords': [
            'depression', 'antidepressants', 'antidepressants medicine', 'anxiety',
            'insomnia', 'sleep', 'mental health', 'lexapro', 'zoloft', 'prozac',
            'celexa', 'cymbalta', 'wellbutrin', 'abilify', 'aplenzin'
        ]
    },
    # --- THYROID / थायरॉयड ---
    {
        'triggers': [
            'thyroid', 'thayroid', 'motapa thyroid', 'thakan thyroid',
            'थायरॉयड', 'थायराइड', 'थायराइड की दवा'
        ],
        'keywords': [
            'thyroid', 'thyroid medicine', 'hypothyroidism', 'synthroid',
            'levothyroxine', 'armour thyroid', 'metabolism'
        ]
    },
    # --- CANCER & TUMOR / कैंसर, ट्यूमर ---
    {
        'triggers': [
            'cancer', 'tumor', 'tumour', 'chemo', 'chemotherapy', 'oncology',
            'कैंसर', 'ट्यूमर', 'कैंसर की दवा'
        ],
        'keywords': [
            'cancer', 'oncology', 'chemotherapy', 'abirapro', 'cyclophosphamide',
            'tamoxifen', 'malignancy'
        ]
    },
    # --- VITAMINS & IMMUNITY / कमजोरी, विटामिन ---
    {
        'triggers': [
            'vitamin', 'vitamins', 'kamjori', 'kamzori', 'weakness', 'thakan',
            'multivitamin', 'calcium', 'iron', 'immunity', 'energy',
            'विटामिन', 'कमजोरी', 'ताकत'
        ],
        'keywords': [
            'vitamins & supplements', 'vitamin', 'calcium', 'iron', 'mineral',
            'multivitamin', 'energy', 'immunity', 'supplement'
        ]
    },
    # --- ANTIBIOTICS & INFECTIONS / इन्फेक्शन, एंटीबायोटिक ---
    {
        'triggers': [
            'antibiotic', 'infection', 'infeksion', 'bacterial', 'ghav', 'pus',
            'jakham', 'foda',
            'इन्फेक्शन', 'एंटीबायोटिक', 'घाव', 'बैक्टीरियल'
        ],
        'keywords': [
            'antibiotic', 'infection', 'bacterial', 'amoxil', 'augmentin',
            'cipro', 'zithromax', 'keflex', 'antimicrobial'
        ]
    }
]

def normalize_text(text):
    """Normalize unicode characters, trim spaces and lower-case text."""
    if not text:
        return ""
    text = unicodedata.normalize('NFKD', text)
    # Remove excessive punctuation while keeping Hindi and English characters intact
    text = re.sub(r'[\'\"\.,\/\?!\(\)\[\]\{\}\+\-\*&%$#@~`^|<>]+', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip().lower()
    return text

def extract_search_tokens(raw_query):
    """
    Cleans the query, filters stop-words, and extracts core search tokens
    with prioritized compound phrase thesaurus expansions.
    """
    norm = normalize_text(raw_query)
    if not norm:
        return [], []

    expanded_terms = set()
    matched_compound = False

    # 1. First Pass: Multi-word Compound Phrase Matching (e.g. 'pet dard', 'सर दर्द', 'blood pressure')
    for entry in MEDICAL_THESAURUS:
        for trigger in entry['triggers']:
            t_norm = normalize_text(trigger)
            if t_norm and (t_norm in norm or norm in t_norm):
                matched_compound = True
                for kw in entry['keywords']:
                    expanded_terms.add(kw)

    # 2. Tokenize into individual words
    raw_tokens = norm.split()
    core_tokens = [w for w in raw_tokens if w not in STOP_WORDS and len(w) > 1]

    # If all tokens were stop words, fall back to raw tokens
    if not core_tokens and raw_tokens:
        core_tokens = raw_tokens

    # 3. Second Pass: Single-word Matching if no compound was matched
    if not matched_compound:
        for word in core_tokens:
            for entry in MEDICAL_THESAURUS:
                for trigger in entry['triggers']:
                    t_norm = normalize_text(trigger)
                    if word == t_norm or (len(word) >= 4 and (word in t_norm or t_norm in word)):
                        for kw in entry['keywords']:
                            expanded_terms.add(kw)

    return core_tokens, list(expanded_terms)

def _build_catalog_search_index():
    """
    Build a compact pure-Python search index across all active medicines, categories, conditions,
    manufacturers, and dosage forms in a single batched DB pass.
    """
    # Pre-compute category counts identically to views.get_categories_with_counts()
    categories_raw = list(HealthCategory.objects.all())
    img_counts = {}
    med_counts = {}
    for cid in CategoryImage.objects.filter(is_active=True).exclude(category_id__isnull=True).values_list('category_id', flat=True):
        img_counts[cid] = img_counts.get(cid, 0) + 1
    for cid in Medicine.objects.filter(is_active=True).exclude(category_id__isnull=True).values_list('category_id', flat=True):
        med_counts[cid] = med_counts.get(cid, 0) + 1

    categories = []
    cat_by_id = {}
    for c in categories_raw:
        item_count = img_counts.get(c.id) or med_counts.get(c.id) or 5
        rec = SimpleNamespace(
            id=c.id,
            name=c.name,
            slug=c.slug,
            item_count=item_count,
            name_l=(c.name or '').lower(),
            desc_l=(c.description or '').lower(),
        )
        categories.append(rec)
        cat_by_id[c.id] = rec
    categories.sort(key=lambda c: c.item_count, reverse=True)

    conditions = []
    for cond in HealthCondition.objects.select_related('category').all():
        c_rec = cat_by_id.get(cond.category_id) or SimpleNamespace(
            name=cond.category.name if cond.category else '',
            slug=cond.category.slug if cond.category else '',
        )
        conditions.append(SimpleNamespace(
            id=cond.id,
            name=cond.name,
            slug=cond.slug,
            category=c_rec,
            name_l=(cond.name or '').lower(),
            desc_l=(cond.description or '').lower(),
        ))

    meds_qs = (
        Medicine.objects.filter(is_active=True)
        .select_related('manufacturer', 'category')
        .prefetch_related('category_image_assets', 'images', 'categories', 'conditions')
        .order_by('name')
    )
    medicines = []
    mfg_counts = {}
    forms_set = set()
    for m in meds_qs:
        mfg_name = m.manufacturer.name if m.manufacturer else ''
        if mfg_name:
            mfg_counts[mfg_name] = mfg_counts.get(mfg_name, 0) + 1
        if m.form:
            forms_set.add(m.form)

        primary_cat_name = m.category.name if m.category else ''
        primary_cat_slug = m.category.slug if m.category else ''
        all_cat_names = tuple((c.name or '').lower() for c in m.categories.all())
        all_cond_names = tuple((cd.name or '').lower() for cd in m.conditions.all())

        medicines.append(SimpleNamespace(
            id=m.id,
            name=m.name,
            slug=m.slug,
            generic_name=m.generic_name,
            brand_name=m.brand_name,
            composition=m.composition,
            form=m.form,
            prescription_required=m.prescription_required,
            manufacturer=SimpleNamespace(name=mfg_name),
            category=SimpleNamespace(name=primary_cat_name, slug=primary_cat_slug) if primary_cat_name else None,
            get_display_image_url=m.get_display_image_url,
            name_l=(m.name or '').lower(),
            generic_l=(m.generic_name or '').lower(),
            brand_l=(m.brand_name or '').lower(),
            aka_l=(m.also_known_as or '').lower(),
            comp_l=(m.composition or '').lower(),
            form_l=(m.form or '').lower(),
            mfg_l=mfg_name.lower(),
            uses_l=(m.uses or '').lower(),
            overview_l=(m.overview or '').lower(),
            desc_l=(m.description or '').lower(),
            how_l=(m.how_it_works or '').lower(),
            primary_cat_l=primary_cat_name.lower(),
            cat_names_l=all_cat_names,
            cond_names_l=all_cond_names,
            sort_key=((m.name or '').lower(), m.name or ''),
        ))

    manufacturers = [
        SimpleNamespace(name=name, medicine_count=cnt)
        for name, cnt in sorted(mfg_counts.items(), key=lambda x: x[0].lower())
    ]
    forms = sorted(forms_set, key=lambda s: s.lower())

    return {
        'medicines': medicines,
        'categories': categories,
        'conditions': conditions,
        'manufacturers': manufacturers,
        'forms': forms,
    }


def get_catalog_search_index():
    """Return L1/L2 cached catalog index for sub-millisecond search across all workers."""
    ver = get_catalog_cache_version()
    media_root = str(settings.MEDIA_ROOT)
    l1_key = (ver, media_root)
    idx = _WORKER_SEARCH_INDEX.get(l1_key)
    if idx is not None:
        return idx

    root_hash = hashlib.sha256(media_root.encode('utf-8')).hexdigest()[:10]
    l2_key = f'catalog_search_idx_v{ver}_{root_hash}'
    idx = cache.get(l2_key)
    if idx is None:
        idx = _build_catalog_search_index()
        cache.set(l2_key, idx, 600)

    if len(_WORKER_SEARCH_INDEX) > 4:
        _WORKER_SEARCH_INDEX.clear()
    _WORKER_SEARCH_INDEX[l1_key] = idx
    return idx


def fast_medicine_catalog_filter(q='', form='', manufacturer=''):
    """Filter active medicines in-memory matching /medicines/ SQL filter semantics at <2ms latency."""
    idx = get_catalog_search_index()
    meds = idx['medicines']
    q_l = q.lower() if q else ''
    form_l = form.lower() if form else ''
    mfg_l = manufacturer.lower() if manufacturer else ''

    if not q_l and not form_l and not mfg_l:
        return meds, idx

    filtered = []
    for m in meds:
        if form_l and form_l not in m.form_l:
            continue
        if mfg_l and mfg_l not in m.mfg_l:
            continue
        if q_l and not (
            q_l in m.name_l
            or q_l in m.generic_l
            or q_l in m.comp_l
            or q_l in m.desc_l
        ):
            continue
        filtered.append(m)
    return filtered, idx


def execute_smart_search(raw_query, for_autocomplete=False):
    """
    Executes a high-relevance multi-tiered search across the cached Medicine catalog index.
    Returns: (medicines_list, matched_categories_list, matched_conditions_list, meta_info)
    """
    if not raw_query or not raw_query.strip():
        return ([], [], [], {})

    core_tokens, expanded_keywords = extract_search_tokens(raw_query)
    clean_query = normalize_text(raw_query)
    if not clean_query:
        return ([], [], [], {})

    idx = get_catalog_search_index()
    all_search_terms = list(set(core_tokens + expanded_keywords))

    scored = []
    for m in idx['medicines']:
        if clean_query in m.name_l or clean_query in m.generic_l or clean_query in m.brand_l:
            score = 100
        elif core_tokens and any(
            t in m.name_l or t in m.generic_l or t in m.brand_l or t in m.aka_l or t in m.comp_l
            for t in core_tokens
        ):
            score = 80
        elif all_search_terms and any(
            term in m.name_l
            or term in m.generic_l
            or term in m.uses_l
            or term in m.primary_cat_l
            or any(term in cn for cn in m.cat_names_l)
            or any(term in cdn for cdn in m.cond_names_l)
            for term in all_search_terms
        ):
            score = 50
        elif (not for_autocomplete) and core_tokens and any(
            t in m.overview_l or t in m.desc_l or t in m.how_l
            for t in core_tokens
        ):
            score = 20
        else:
            continue
        scored.append((score, m))

    scored.sort(key=lambda pair: (-pair[0], pair[1].sort_key))
    scored_medicines = [pair[1] for pair in scored]

    matched_categories = [
        c for c in idx['categories']
        if clean_query in c.name_l or any(term in c.name_l or term in c.desc_l for term in all_search_terms)
    ][:6]

    matched_conditions = [
        cd for cd in idx['conditions']
        if clean_query in cd.name_l or any(term in cd.name_l or term in cd.desc_l for term in all_search_terms)
    ][:6]

    meta_info = {
        'clean_query': clean_query,
        'core_tokens': core_tokens,
        'expanded_keywords': expanded_keywords,
        'has_symptom_expansion': len(expanded_keywords) > 0,
    }

    return (scored_medicines, matched_categories, matched_conditions, meta_info)
