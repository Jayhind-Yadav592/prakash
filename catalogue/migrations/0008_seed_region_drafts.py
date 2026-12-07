from django.db import migrations


REGION_DRAFTS = [
    {
        'slug': 'africa',
        'region_name': 'Africa',
        'target_countries': 'Nigeria, Kenya, Ghana, Tanzania, Uganda, South Africa, Ethiopia',
        'title': 'Bulk Medicine Exporter to Africa | PRC SURGICAL',
        'meta_description': (
            'PRC SURGICAL supplies bulk medicines, surgical instruments, and orthopedic products '
            'from India to licensed importers and hospitals across Africa.'
        ),
        'hero_heading': 'Bulk Pharmaceutical & Surgical Export Supply to Africa',
        'intro_copy': (
            'PRC SURGICAL supplies bulk finished pharmaceutical formulations, sterile injectables, '
            'surgical consumables, and orthopedic products from India to licensed importers, '
            'distributors, and hospitals across Africa.'
        ),
        'catalog_focus': (
            'Oral tablets, capsules, injectables, oncology medicines, antimicrobials, diabetic '
            'and cardiac formulations, surgical instruments, and hospital orthopedic supports sourced '
            'from WHO-GMP certified manufacturers.'
        ),
        'export_process': (
            'Share your product schedule, dosage strengths, and order quantities with our export desk '
            'to receive a formal quotation, commercial invoice, packing list, certificate of origin, '
            'and consignment batch details.'
        ),
        'compliance_notes': (
            'Shipments include batch Certificate of Analysis (COA) documentation where available. '
            'Buyers are responsible for valid national import permits and product admissibility '
            'under their local drug regulatory authority.'
        ),
        'is_published': False,
        'display_order': 1,
    },
    {
        'slug': 'uae-middle-east',
        'region_name': 'UAE & Middle East',
        'target_countries': 'United Arab Emirates, Saudi Arabia, Oman, Qatar, Kuwait, Bahrain',
        'title': 'Pharma & Surgical Supplier UAE Middle East | PRC SURGICAL',
        'meta_description': (
            'Wholesale pharmaceutical and surgical export supply from India for licensed importers, '
            'healthcare distributors, and hospitals across UAE and the Middle East.'
        ),
        'hero_heading': 'Wholesale Pharmaceutical & Surgical Supplier for UAE & Middle East',
        'intro_copy': (
            'PRC SURGICAL supplies to licensed importers, distributors, and hospitals across the '
            'United Arab Emirates and wider Middle East procurement corridors with documented '
            'pharmaceutical and hospital product consignments from India.'
        ),
        'catalog_focus': (
            'Hospital procurement pharmaceuticals, critical-care injectables, cardiac and metabolic '
            'therapies, vitamins and supplements, surgical consumables, and orthopedic braces '
            'sourced from WHO-GMP certified manufacturers.'
        ),
        'export_process': (
            'Submit B2B quantity inquiries for formal proforma quotation and consignment dispatch '
            'documentation including commercial invoice, packing list, and certificate of origin.'
        ),
        'compliance_notes': (
            'Cold-chain and ambient handling requirements may be requested at inquiry stage. '
            'Destination import licensing, ministry approvals, and customs clearance remain the '
            'licensed importer responsibility.'
        ),
        'is_published': False,
        'display_order': 2,
    },
    {
        'slug': 'cambodia-southeast-asia',
        'region_name': 'Cambodia & Southeast Asia',
        'target_countries': 'Cambodia, Vietnam, Myanmar, Philippines',
        'title': 'Bulk Medicine Exporter to Cambodia & SE Asia | PRC SURGICAL',
        'meta_description': (
            'PRC SURGICAL supplies bulk generic medicines and surgical consumables from India to '
            'licensed importers, clinics, and hospitals in Cambodia and Southeast Asia.'
        ),
        'hero_heading': 'Pharmaceutical & Surgical Export Supply for Cambodia & Southeast Asia',
        'intro_copy': (
            'PRC SURGICAL supplies to licensed importers, distributors, and hospitals in Cambodia '
            'and Southeast Asia seeking dependable bulk sourcing of Indian finished formulations, '
            'surgical instruments, and clinical consumables.'
        ),
        'catalog_focus': (
            'Bulk generic tablets, pediatric and adult formulations, anti-infectives, respiratory '
            'and digestive medicines, surgical supplies, and rehabilitation supports sourced from '
            'WHO-GMP certified manufacturers.'
        ),
        'export_process': (
            'Inquiry-led B2B export workflow covering proforma invoice issuance, batch documentation '
            'coordination, commercial invoice, packing list, and certificate of origin.'
        ),
        'compliance_notes': (
            'Consignments are prepared for licensed commercial entities only; local product registration '
            'and destination customs compliance rest with the importing organization.'
        ),
        'is_published': False,
        'display_order': 3,
    },
    {
        'slug': 'bangladesh-pakistan-south-asia',
        'region_name': 'Bangladesh, Pakistan & South Asia',
        'target_countries': 'Bangladesh, Pakistan, Sri Lanka, Nepal',
        'title': 'Pharma Exporter Bangladesh & South Asia | PRC SURGICAL',
        'meta_description': (
            'Wholesale specialty pharmaceuticals, oncology formulations, and hospital surgical '
            'supplies exported from India to licensed buyers in Bangladesh and South Asia.'
        ),
        'hero_heading': 'Bulk Medicine & Surgical Exporter for Bangladesh, Pakistan & South Asia',
        'intro_copy': (
            'PRC SURGICAL supplies to licensed importers, distributors, and hospitals across '
            'Bangladesh, Pakistan, and regional South Asian markets (excluding domestic India sales) '
            'with documented export batches of specialty medicines and surgical equipment.'
        ),
        'catalog_focus': (
            'Specialty oncology formulations, cardiovascular and diabetes therapies, injectables, '
            'hospital surgical instruments, and orthopedic products sourced from WHO-GMP certified manufacturers.'
        ),
        'export_process': (
            'Dedicated B2B export desk reviews buyer business eligibility and item schedules prior '
            'to quotation, advance wire settlement, and export customs documentation.'
        ),
        'compliance_notes': (
            'Each shipment carries batch COA and commercial export records where available. '
            'Buyers must hold applicable national import permits under regional health authority rules.'
        ),
        'is_published': False,
        'display_order': 4,
    },
    {
        'slug': 'norway-europe',
        'region_name': 'Norway & Europe',
        'target_countries': 'Norway, Nordic & European Licensed Importers',
        'title': 'Wholesale Pharma & Surgical Exporter Europe | PRC SURGICAL',
        'meta_description': (
            'PRC SURGICAL supplies bulk pharmaceutical formulations and surgical instruments from '
            'India for licensed importers and hospital buyers in Norway and Europe.'
        ),
        'hero_heading': 'Bulk Pharmaceutical & Surgical Supply for Norway & Europe',
        'intro_copy': (
            'PRC SURGICAL supplies to licensed importers, distributors, and hospitals in Norway '
            'and European markets seeking documented bulk sourcing of medicines, surgical instruments, '
            'and orthopedic products from India.'
        ),
        'catalog_focus': (
            'Finished pharmaceutical dosage forms, sterile injectables, surgical supplies, and '
            'orthopedic products sourced from WHO-GMP certified manufacturers with batch traceability.'
        ),
        'export_process': (
            'Formal B2B inquiry verification followed by quotation, batch COA sharing upon request, '
            'commercial invoice, packing list, and certificate of origin.'
        ),
        'compliance_notes': (
            'Licensed buyers must verify European/Norwegian import authorizations and local regulatory '
            'permissibility prior to order confirmation.'
        ),
        'is_published': False,
        'display_order': 5,
    },
]


def seed_regions(apps, schema_editor):
    RegionLandingPage = apps.get_model('catalogue', 'RegionLandingPage')
    for data in REGION_DRAFTS:
        RegionLandingPage.objects.get_or_create(slug=data['slug'], defaults=data)


def unseed_regions(apps, schema_editor):
    RegionLandingPage = apps.get_model('catalogue', 'RegionLandingPage')
    RegionLandingPage.objects.filter(slug__in=[d['slug'] for d in REGION_DRAFTS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('catalogue', '0007_add_seo_indexable_and_region_landing_page'),
    ]

    operations = [
        migrations.RunPython(seed_regions, unseed_regions),
    ]
