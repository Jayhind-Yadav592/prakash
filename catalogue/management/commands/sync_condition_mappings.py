from django.core.management.base import BaseCommand
from catalogue.models import HealthCategory, HealthCondition, Medicine


CONDITION_MEDICINE_MAP = {
    ('cancer', 'breast-cancer'): [
        'Anaday 1MG Tablet',
        'Anastrozole 1MG Tablet',
        'Anastrozole Tablet',
        'Arimidex 1MG Tablet',
        'Femistra',
        'Fempro 2.5MG Tablet',
        'Exemestane Tablet 25MG',
        'Fulvestrant Injection',
        'Alpelisib',
        'Palbace 125MG',
        'Lapatinib Ditosylate Tablet',
        'Everolimus 5MG',
        'Ibyra 150MG Olaparib Tablet',
        'Capecite',
        'Capegard 500 Tablet',
        'Cyclophosphamide 50MG Tablet',
        'Pmbc Tablet',
        'Peg Grafeel',
    ],
    ('cancer', 'lung-cancer'): [
        'Gefticip 250MG Tablet',
        'Geftinat 250MG',
        'Tafinlar Dabrafenib 50MG And 75MG Capsule',
        'Decmax 8MG Tablet',
        'Peg Grafeel',
    ],
    ('cancer', 'blood-cancer'): [
        'Glivec 400MG Tablet',
        'Imatib 400MG',
        'Veenat 100 Capsule',
        'Lenalid 15MG Lenalidomide Capsule',
        'Lenalid Lenalidomide 10MG',
        'Lenalidomide Revlimid Tablet',
        'Revlimid Tablet',
        'Peg L Aspatero Injection',
        'Cyclophosphamide 50MG Tablet',
        'Revolade 50 Eltrombopag Olamine 50MG',
        'Riborea',
        'Decmax 8MG Tablet',
        'Peg Grafeel',
    ],
    ('cancer', 'prostate-cancer'): [
        'Abirapro',
        'Xbira 250MG',
        'Ibyra 150MG Olaparib Tablet',
        'Peg Grafeel',
    ],
    ('cancer', 'colon-cancer'): [
        'Capecite',
        'Capegard 500 Tablet',
        'Peg Grafeel',
    ],
    ('diabetes', 'type-2-diabetes'): [
        'Glimepiride 4MG',
        'Glucotrol Xl',
        'Invokana',
        'Januvia 25MG',
        'Jardiance 25MG Tablet',
        'Metformin',
        'Wegovy 1.7MG',
    ],
    ('diabetes', 'gestational-diabetes'): [
        'Metformin',
    ],
    ('heart-health', 'high-blood-pressure'): [
        'Amlodipine',
        'Atenolol',
        'Benicar 20MG',
        'Bystolic',
        'Carvedilol',
        'Clonidine',
        'Hydrochlorothiazide',
        'Lisinopril',
        'Losartan',
        'Metoprolol',
    ],
    ('heart-health', 'high-cholesterol'): [
        'Atorvastain',
        'Ezetrol',
        'Livalo',
        'Pravastatin',
        'Rosuvastatin',
    ],
    ('heart-health', 'heart-failure'): [
        'Bystolic',
        'Carvedilol',
        'Hydrochlorothiazide',
        'Lisinopril',
        'Losartan',
        'Metoprolol',
        'Jardiance 25MG Tablet',
    ],
    ('pain-relief', 'headache'): [
        'Aleve',
        'Aspirin',
        'Co Codamol',
        'Motrin',
        'Naprosyn',
        'Panadol',
        'Saridon Adv',
    ],
    ('pain-relief', 'fever'): [
        'Aleve',
        'Aspirin',
        'Motrin',
        'Naprosyn',
        'Panadol',
    ],
    ('pain-relief', 'muscle-pain'): [
        'Aleve',
        'Cataflam',
        'Co Codamol',
        'Motrin',
        'Naprosyn',
        'Panadol',
        'Tramadol',
        'Voltaren Gel',
    ],
    ('pain-relief', 'joint-pain'): [
        'Aleve',
        'Aspirin',
        'Cataflam',
        'Celebrex',
        'Motrin',
        'Naprosyn',
        'Panadol',
        'Tramadol',
        'Voltaren Gel',
    ],
    ('respiratory-health', 'asthma'): [
        'Albuterol USP2MG',
        'Atrovent',
        'Brea Ellipta',
        'Dulera',
        'Dupixent',
        'Fasenra Benralizumab Injection',
        'Montelukast',
        'Prednisolone 5MG',
    ],
    ('respiratory-health', 'copd'): [
        'Albuterol USP2MG',
        'Atrovent',
        'Brea Ellipta',
        'Dulera',
        'Dupixent',
        'Prednisolone 5MG',
    ],
    ('respiratory-health', 'bronchitis'): [
        'Albuterol USP2MG',
        'Atrovent',
        'Benadryl',
        'Prednisolone 5MG',
        'Zyrtec D',
    ],
    ('vitamins-supplements', 'vitamin-d-deficiency'): [
        'Colecalciferol D3',
    ],
    ('vitamins-supplements', 'b12-deficiency'): [
        'Cyanocobalamin B12',
    ],
    ('vitamins-supplements', 'iron-deficiency'): [
        'Ascorbic Acid C',
    ],
}


class Command(BaseCommand):
    help = 'Map active medicines to their clinically matching HealthConditions.'

    def handle(self, *args, **options):
        meds_by_name = {m.name: m for m in Medicine.objects.filter(is_active=True)}
        conds_by_key = {
            (c.category.slug, c.slug): c
            for c in HealthCondition.objects.select_related('category').all()
        }

        total_links = 0
        for key, med_names in CONDITION_MEDICINE_MAP.items():
            cond = conds_by_key.get(key)
            if not cond:
                self.stdout.write(self.style.WARNING(f'Condition not found: {key}'))
                continue

            matched = []
            for name in med_names:
                med = meds_by_name.get(name)
                if not med:
                    self.stdout.write(self.style.WARNING(f'Medicine not found: {name}'))
                    continue
                matched.append(med)
                # Set primary subcategory only if unset and within the same category
                if not med.subcategory_id and med.category_id == cond.category_id:
                    med.subcategory = cond
                    med.save(update_fields=['subcategory'])

            cond.all_medicines.add(*matched)
            total_links += len(matched)
            self.stdout.write(f'{cond.category.name} -> {cond.name}: linked {len(matched)} medicines')

        self.stdout.write(self.style.SUCCESS(f'Successfully synced {total_links} condition-medicine links.'))
