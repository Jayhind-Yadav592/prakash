from django.db import migrations


HOSPITAL_EQUIPMENT_SLUGS = [
    'hospital-beds',
    'medical-air-mattresses',
    'cpm-machines',
    'suction-machines',
    'electric-wheelchair',
    'foldable-orthopedic-wheelchair',
    'manual-wheelchair',
    'adjustable-folding-medical-walker',
    'walker',
    'aluminum-underarm-orthopedic-crutches',
    'crutches',
    'orthopedic-walking-cane',
    'walking-sticks',
]

MEDICAL_CONSUMABLES_SLUGS = [
    'sterile-powder-free-surgical-latex-gloves',
    'sms-sterile-blue-surgical-drape-sheet',
    'surgical-mesh-hernia-mesh',
    'endotracheal-tubes-et-tubes',
    'laryngeal-mask-airway-lma',
    'breathing-circuits',
    'ventilator-consumables',
    'oxygen-masks',
    'nebulizer-kits',
    'suction-catheters',
    'feeding-tubes-ryles-tube',
    'chest-drainage-kits',
    'surgical-drains-jp-drain',
    'drainage-bags',
    'urine-bags',
    'ostomy-bags',
    'pop-bandage',
    'fiberglass-casting-material',
]

HUB_DEFINITIONS = [
    (
        'hospital-equipment',
        'Hospital Equipment',
        'Wholesale hospital beds, medical air mattresses, wheelchairs, walkers, crutches, CPM machines, and suction equipment supplied from India for B2B buyers.',
        HOSPITAL_EQUIPMENT_SLUGS,
    ),
    (
        'medical-consumables',
        'Medical Consumables',
        'Bulk sterile surgical latex gloves, surgical drapes, airway tubes, breathing circuits, catheters, drainage and urine bags, surgical mesh, and casting supplies.',
        MEDICAL_CONSUMABLES_SLUGS,
    ),
]


def _invalidate_cache_safely():
    try:
        from catalogue.models import bump_catalog_cache
        bump_catalog_cache()
    except Exception:
        pass


def add_equipment_consumables_hubs(apps, schema_editor):
    """Add Hospital Equipment and Medical Consumables hubs via M2M links only."""
    HealthCategory = apps.get_model('catalogue', 'HealthCategory')
    Medicine = apps.get_model('catalogue', 'Medicine')
    Through = Medicine.categories.through

    for slug, name, description, med_slugs in HUB_DEFINITIONS:
        category, _ = HealthCategory.objects.get_or_create(
            slug=slug,
            defaults={'name': name, 'description': description},
        )
        med_ids = Medicine.objects.filter(slug__in=med_slugs).values_list('id', flat=True)
        for med_id in med_ids:
            Through.objects.get_or_create(
                medicine_id=med_id,
                healthcategory_id=category.id,
            )

    _invalidate_cache_safely()


def remove_equipment_consumables_hubs(apps, schema_editor):
    """Detach Phase 4B M2M links and remove the two hub categories if unused as primary FK."""
    HealthCategory = apps.get_model('catalogue', 'HealthCategory')
    Medicine = apps.get_model('catalogue', 'Medicine')
    Through = Medicine.categories.through

    for slug, _name, _description, med_slugs in HUB_DEFINITIONS:
        category = HealthCategory.objects.filter(slug=slug).first()
        if not category:
            continue
        med_ids = list(Medicine.objects.filter(slug__in=med_slugs).values_list('id', flat=True))
        if med_ids:
            Through.objects.filter(healthcategory_id=category.id, medicine_id__in=med_ids).delete()
        if not Medicine.objects.filter(category_id=category.id).exists() and not Through.objects.filter(healthcategory_id=category.id).exists():
            category.delete()

    _invalidate_cache_safely()


class Migration(migrations.Migration):

    dependencies = [
        ('catalogue', '0009_add_performance_indexes'),
    ]

    operations = [
        migrations.RunPython(
            add_equipment_consumables_hubs,
            reverse_code=remove_equipment_consumables_hubs,
        ),
    ]
