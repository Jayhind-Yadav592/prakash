import hashlib
from pathlib import Path
from PIL import Image
from django.core.management.base import BaseCommand
from django.utils.text import slugify
from django.conf import settings
from catalogue.models import HealthCategory, Manufacturer, Medicine, MedicineImage, CategoryImage
from catalogue.dashboard_views import clear_catalog_cache


ORTHOPEDIC_PRODUCTS_CATALOG = [
    {
        'name': 'Orthopedic Bone Cement (Antibiotic-Loaded)',
        'seo_base': 'Orthopedic_Bone_Cement_Antibiotic_Loaded',
        'generic_name': 'Radiopaque Polymethylmethacrylate (PMMA) Bone Cement with Gentamicin',
        'composition': 'Sterile sterile-packed PMMA copolymer powder pouch containing pre-blended gentamicin sulfate (1.0 g active per 40 g dose) and barium sulfate radiopacifier, paired with sterile methylmethacrylate liquid monomer ampoule.',
        'form': 'Orthopedic Bone Cement',
        'route': 'Surgical Fixation',
        'strength': '40 g Medium-Viscosity / 1.0 g Antibiotic',
        'pack_size': '1 Sterile Double-Pouch Dose (Powder + Liquid + Mixing Set)',
        'drug_type': 'Sterile Surgical Bone Cement',
        'overview': 'Antibiotic-loaded radiopaque PMMA orthopedic bone cement formulated for immediate prosthesis fixation in primary and revision arthroplasty with localized broad-spectrum antimicrobial prophylaxis.',
        'uses': 'Cemented hip, knee, and shoulder joint replacement arthroplasty, infected joint spacer fabrication, and revision orthopedic stabilization.',
        'how_it_works': 'Combines rapid polymer-monomer curing to anchor joint implants firmly onto cancellous bone while locally eluting gentamicin into peri-implant tissue.',
        'dosage_information': 'Mix aseptic powder and monomer cleanly for 30–45 seconds in vacuum mixing bowl; apply during optimal dough phase prior to seating prosthesis.',
        'precautions': 'Ensure adequate operating room ventilation during monomer mixing. Monitor blood pressure closely during pressurized medullary canal cementation.',
        'storage': 'Store below 25°C away from direct light and flammable vapor sources.',
    },
    {
        'name': 'ACL/PCL Reconstruction Kits',
        'seo_base': 'ACL_PCL_Reconstruction_Kits',
        'generic_name': 'Orthopedic Arthroscopic Cruciate Ligament Fixation Hardware & Tray Kit',
        'composition': 'Sterilizable medical stainless steel instrument tray containing titanium-alloy cannulated interference screws (7–10 mm), cortical suspensory fixation button, braided UHMWPE graft sutures, and arthroscopic drill guide.',
        'form': 'Ligament Reconstruction Kit',
        'route': 'Arthroscopic Surgery',
        'strength': 'Multi-Size Titanium Screws (7/8/9/10 mm) + Suspensory Loop',
        'pack_size': 'Complete Surgical Fixation Set in Autoclave Tray',
        'drug_type': 'Orthopedic Arthroscopic Implant Kit',
        'overview': 'Comprehensive ACL and PCL arthroscopic ligament reconstruction implant and fixation hardware set providing secure tibial/femoral tunnel graft anchoring and reproducible anatomic tensioning.',
        'uses': 'Primary and revision Anterior Cruciate Ligament (ACL) and Posterior Cruciate Ligament (PCL) sports medicine arthroscopic reconstructions.',
        'how_it_works': 'Suspensory femoral cortical fixation pairs with bi-directional interference screw compression inside bone tunnels for high initial pull-out stability.',
        'dosage_information': 'Select matching tunnel reamer and screw diameter based on harvested autograft/allograft thickness under direct arthroscopic visualization.',
        'precautions': 'Clean, inspect, and autoclave tray & reusable guides per validated hospital CSSD sterilization cycle; implants are strictly single-patient use.',
        'storage': 'Store dry in controlled surgical sterile supply room.',
    },
    {
        'name': 'Walker',
        'seo_base': 'Walker',
        'generic_name': 'Foldable Anodized Aluminum Adult Reciprocal Mobility Walker Frame',
        'composition': 'Lightweight anodized champagne-silver tubular aluminum A-frame with twin one-button folding crossbars, ergonomic contoured navy grips, push-button telescopic legs, and four high-traction grey rubber ferrules.',
        'form': 'Mobility Walker',
        'route': 'Mobility & Rehabilitation',
        'strength': 'Height Adjustable (79–97 cm) / 135 kg Load Capacity',
        'pack_size': '1 Pre-Assembled Folding Unit (4 / Master Carton)',
        'drug_type': 'Orthopedic Mobility Aid',
        'overview': 'Sturdy four-tip folding adult orthopedic medical walker engineered for balanced post-operative weight-bearing ambulation, geriatric support, and effortless compact flat-folding storage.',
        'uses': 'Early post-operative gait retraining following hip/knee arthroplasty, lower-limb fracture recovery, elderly balance support, and neurological rehabilitation.',
        'how_it_works': 'Wide four-point non-slip rubber base distributes upper-body weight steadily around the user, enabling safe step-through or reciprocal walking.',
        'dosage_information': 'Adjust all four leg extension pins equally so handgrips align with standing crease of user’s wrists when elbows flex 15–20 degrees.',
        'precautions': 'Verify dual folding release paddles snap securely into locked position before bearing weight. Inspect rubber ferrules routinely for wear.',
        'storage': 'Fold flat and keep in clean dry facility away from moisture.',
    },
    {
        'name': 'Crutches',
        'seo_base': 'Crutches',
        'generic_name': 'Pair of Ergonomic Adjustable Forearm Lofstrand Aluminum Crutches',
        'composition': 'High-strength brushed aircraft-grade aluminum shafts fitted with anatomical molded slate-blue closed forearm cuffs, soft palm-pressure handgrips, dual push-button height locks, and pivoting shock-absorbing ferrules.',
        'form': 'Forearm Crutches (Pair)',
        'route': 'Mobility & Rehabilitation',
        'strength': 'Cuff & Shaft Telescoping / 120 kg Pair Rating',
        'pack_size': '1 Matched Pair (Left & Right)',
        'drug_type': 'Orthopedic Ambulation Device',
        'overview': 'European-style ergonomic forearm (Lofstrand) aluminum crutches delivering agile wrist-free balance, superior posture alignment, and reduced axillary nerve compression compared to underarm frames.',
        'uses': 'Partial and non-weight-bearing lower-extremity fracture ambulation, ankle sprain unloading, ACL rehabilitation, and long-term mobility support.',
        'how_it_works': 'Channels patient support forces smoothly through forearm cuff and angled grip directly onto high-grip rubber tips.',
        'dosage_information': 'Set lower shaft height for 15-degree elbow bend and upper cuff 3–5 cm below elbow olecranon; always engage double snap pins firmly.',
        'precautions': 'Avoid wet smooth floors without non-slip ferrules intact; verify tightening collars prior to patient ambulation.',
        'storage': 'Store indoors cleanly away from corrosive chemicals.',
    },
    {
        'name': 'Walking Sticks',
        'seo_base': 'Walking_Sticks',
        'generic_name': 'Height-Adjustable Anodized Aluminum T-Handle Orthopedic Walking Cane',
        'composition': 'Reinforced matte bronze-black anodized aluminum telescopic cane shaft featuring ergonomic contoured grip handle, braided nylon wrist cord, anti-rattle locking silencer ring, and broad suction rubber tip.',
        'form': 'Walking Stick / Cane',
        'route': 'Mobility & Rehabilitation',
        'strength': '10-Step Height Lock (72–95 cm) / 110 kg Capacity',
        'pack_size': '1 Individual Unit (20 / Export Carton)',
        'drug_type': 'Orthopedic Mobility Aid',
        'overview': 'Sleek imported telescopic T-handle orthopedic walking stick crafted for quiet, rattle-free daily gait stability, confident curb traction, and comfortable pressure distribution across the palm.',
        'uses': 'Mild osteoarthritis gait relief, unilateral knee/hip unloading, geriatric balance support, and post-rehab transitional ambulation.',
        'how_it_works': 'Shifts up to 20–25% of single-leg joint load smoothly down the central aluminum column into an articulated rubber contact pad.',
        'dosage_information': 'Hold on the side opposite the affected weaker leg; adjust height so cane handle aligns level with greater trochanter / wrist crease.',
        'precautions': 'Inspect push-button detent engagement and bottom rubber tread thickness weekly.',
        'storage': 'Keep in cool dry display or warehouse storage.',
    },
    {
        'name': 'Manual Wheelchair',
        'seo_base': 'Manual_Wheelchair',
        'generic_name': 'Lightweight Imported Aluminum Folding Self-Propelled Manual Wheelchair',
        'composition': 'Corrosion-resistant matte gunmetal aluminum double-cross-brace frame, breathable honeycomb mesh seat & backrest cushion, flip-up padded desk armrests, 24-inch quick-release spoked hand-rim wheels, and swing-away footrests.',
        'form': 'Manual Wheelchair',
        'route': 'Mobility & Patient Transport',
        'strength': 'Seat Width 46 cm (18") / 120 kg Load Capacity',
        'pack_size': '1 Complete Folding Unit in Export Carton',
        'drug_type': 'Hospital & Home Mobility Equipment',
        'overview': 'Imported ultra-maneuverable folding aluminum manual wheelchair combining breathable cushioned seating, easy caregiver push handles with attendant brakes, and compact fold-flat transport portability.',
        'uses': 'Hospital patient transfers, orthopedic recovery transport, daily indoor/outdoor mobility for post-surgical and physically impaired individuals.',
        'how_it_works': 'Low-rolling-resistance sealed bearing spoked wheels with outer composite hand-rims provide smooth effortless propulsion and quick lock-out parking brakes.',
        'dosage_information': 'Engage dual toggle wheel locks fully before patient transfer into or out of seat; adjust footrest length for neutral thigh posture.',
        'precautions': 'Lock parking brakes securely on inclines. Regularly verify quick-release axle pins click cleanly into hubs.',
        'storage': 'Store folded vertically or horizontally in dry indoor facility.',
    },
    {
        'name': 'Electric Wheelchair',
        'seo_base': 'Electric_Wheelchair',
        'generic_name': 'Foldable Motorized Power Wheelchair with Proportional Joystick & Lithium Battery',
        'composition': 'Aircraft-grade matte charcoal & cobalt aluminum chassis housing dual 250W brushless hub drive motors, removable under-seat lithium battery pack, 360-degree proportional joystick controller, padded ergonomic backrest/seat, and anti-tippers.',
        'form': 'Electric Power Wheelchair',
        'route': 'Mobility & Rehabilitation',
        'strength': 'Dual 250W Motors / 24V Lithium / 130 kg Capacity',
        'pack_size': '1 Complete Power Wheelchair with Charger & Manual',
        'drug_type': 'Motorized Rehabilitation Equipment',
        'overview': 'Compact folding electric power wheelchair designed for smooth zero-effort indoor turning, electromagnetic automatic hill-hold braking, and effortless trunk portability.',
        'uses': 'Long-distance independent patient mobility, geriatric care, neuromuscular impairment support, and extended post-operative orthopedic recovery.',
        'how_it_works': 'Proportional joystick modulates dual DC brushless motors cleanly while electromagnetic fail-safe brakes automatically engage the instant joystick returns to center.',
        'dosage_information': 'Power off joystick before patient transfer; charge battery pack completely via supplied smart charger after daily use.',
        'precautions': 'Avoid driving through deep standing water; ensure rear anti-tip wheels remain lowered on steep ramps.',
        'storage': 'Store indoors in clean dry room with battery maintained between 40–80% during long storage.',
    },
    {
        'name': 'Knee Brace',
        'seo_base': 'Knee_Brace',
        'generic_name': '3D Knitted Elastic Compression Knee Support Brace with Silicone Patella Pad',
        'composition': 'Medical-grade circular-knitted breathable navy-and-grey polyamide elastane sleeve integrating a viscoelastic contoured gel patella massage ring and twin bilateral flexible spiral steel stays.',
        'form': 'Compression Knee Brace',
        'route': 'Orthopedic Bracing',
        'strength': 'Sizes S / M / L / XL (Bilateral Fit)',
        'pack_size': 'Single Unit Retail / Clinical Box (24 / Carton)',
        'drug_type': 'Orthopedic Soft Support Brace',
        'overview': 'Anatomical 3D circular-knitted orthopedic compression knee support brace with integrated silicone patellar stabilizer pad and spiral spring stays for dynamic proprioceptive joint support.',
        'uses': 'Knee osteoarthritis pain relief, patellofemoral tracking syndrome, mild collateral ligament sprains, post-arthroscopy effusion control, and sports injury prevention.',
        'how_it_works': 'Graduated medical compression boosts local circulation and neuromuscular proprioception while the contoured gel ring guides patellar alignment.',
        'dosage_information': 'Slide sleeve upward until kneecap sits centrally within the contoured silicone ring without popliteal crease bunching.',
        'precautions': 'Remove overnight unless advised by clinician; discontinue if numbness, tingling, or skin irritation occurs.',
        'storage': 'Store flat in clean dry shelf away from direct sunlight.',
    },
    {
        'name': 'Back Support',
        'seo_base': 'Back_Support',
        'generic_name': 'Ergonomic High-Back Thoracolumbar Mechanical Pulley Orthopedic Back Brace',
        'composition': 'Rigid/semi-rigid anatomical breathable 3D air-mesh posterior lumbar plate paired with dual mechanical draw-cord pulley compression straps and wide hook-and-loop abdominal closure.',
        'form': 'Lumbar Back Support Brace',
        'route': 'Spinal & Orthopedic Care',
        'strength': 'Mechanical Advantage Pulley System / Adjustable S–XXL',
        'pack_size': '1 Individual Clinical Brace Unit',
        'drug_type': 'Spinal Stabilization Orthosis',
        'overview': 'High-compression imported orthopedic back support brace featuring a mechanical cord-pulley tightening system allowing one-handed progressive lumbar unloading without strain.',
        'uses': 'Acute lower back pain, lumbar disc herniation support, spinal stenosis, sciatica, spondylolisthesis, and post-laminectomy stabilization.',
        'how_it_works': 'Pulley mechanism amplifies pull force cleanly to create uniform intra-abdominal hydrostatic pressure that reduces axial load across lumbar vertebrae.',
        'dosage_information': 'Center posterior lumbar pad firmly along small of back, fasten front abdominal belt snugly, then pull twin side cords to comfortable firm support.',
        'precautions': 'Do not overtighten to the point of abdominal discomfort or restricted breathing; wear over thin cotton undergarment.',
        'storage': 'Keep Velcro tabs fastened in clean dry storage below 30°C.',
    },
    {
        'name': 'Cervical Collar',
        'seo_base': 'Cervical_Collar',
        'generic_name': 'Anatomically Contoured Soft Medical Foam Orthopedic Cervical Neck Collar',
        'composition': 'Medium-density anatomical polyurethane open-cell foam core contoured under chin and mandible, upholstered in dark navy breathable cotton stockinette with wide rear Velcro fastening.',
        'form': 'Soft Cervical Collar',
        'route': 'Spinal & Orthopedic Care',
        'strength': 'Contoured Depth (7.5 / 9.0 / 10.5 cm) Adjustable',
        'pack_size': '1 Clean Sealed Unit (30 / Box)',
        'drug_type': 'Orthopedic Cervical Support',
        'overview': 'Lightweight anatomically sculpted soft foam cervical collar delivering gentle warmth, chin cradling alignment, and motion restriction reminder for neck strain and whiplash recovery.',
        'uses': 'Cervical spondylosis, acute neck muscle spasm, mild cervical disc prolapse, minor whiplash injuries, and torticollis pain relief.',
        'how_it_works': 'Transfers partial head weight gently from fatigued cervical paraspinal muscles onto clavicular and scapular base while keeping gentle neutral posture.',
        'dosage_information': 'Position chin securely in anterior contoured scoop and fasten rear Velcro strap snugly while maintaining comfortable swallowing and airway clearance.',
        'precautions': 'Not intended for unstable cervical spine fractures requiring rigid immobilization. Clean removable sleeve gently by hand washing.',
        'storage': 'Store uncompressed in clean cool dry environment.',
    },
    {
        'name': 'Shoulder Immobilizer',
        'seo_base': 'Shoulder_Immobilizer',
        'generic_name': 'Breathable Mesh Orthopedic Shoulder Sling & Chest Swathe Immobilizer Brace',
        'composition': 'Padded slate-blue breathable 3D spacer-mesh elbow/forearm cradle sling with adjustable cushioned neck-shoulder strap and wide detachable torso chest-swathe immobilization belt.',
        'form': 'Shoulder Immobilizer',
        'route': 'Upper-Limb Immobilization',
        'strength': 'Universal Adjustable (Left / Right Shoulder)',
        'pack_size': '1 Individual Clinical Pack',
        'drug_type': 'Orthopedic Immobilization Orthosis',
        'overview': 'Clinical upper-limb shoulder immobilizer combining an ergonomic forearm sling and circumferential torso swathe to prevent humeral abduction and external rotation during healing.',
        'uses': 'Shoulder dislocation reduction care, rotator cuff tear repair, proximal humeral fractures, clavicle fractures, and acromioclavicular joint injury immobilization.',
        'how_it_works': 'Anchors flexed elbow snugly against chest wall via swathe strap while offloading arm weight symmetrically across contralateral shoulder.',
        'dosage_information': 'Seat elbow deeply inside posterior pouch corner, support forearm at 90 degrees, cross padded strap over opposite shoulder, and wrap torso swathe securely.',
        'precautions': 'Keep padded neck pad centered to avoid brachial plexus pressure; monitor fingers for normal warmth and capillary refill.',
        'storage': 'Store flat in cool dry shelf away from sharp hooks.',
    },
    {
        'name': 'Fiberglass Casting Material',
        'seo_base': 'Fiberglass_Casting_Material',
        'generic_name': 'Water-Activated Synthetic Polyurethane Resin Knitted Fiberglass Casting Tape',
        'composition': 'Extensible multi-directional knitted fiberglass substrate impregnated with clean moisture-cured polyurethane resin, hermetically sealed in foil barrier pouches.',
        'form': 'Fiberglass Casting Tape',
        'route': 'Fracture Immobilization',
        'strength': '7.5 cm / 10 cm x 3.6 m Rolls (Radiolucent)',
        'pack_size': 'Box of 10 Hermetically Sealed Rolls',
        'drug_type': 'Orthopedic Casting Consumable',
        'overview': 'Ultra-lightweight high-strength synthetic fiberglass orthopedic casting tape delivering rapid 3–5 minute set time, 20-minute weight-bearing strength, and superior X-ray radiolucency.',
        'uses': 'Rigid circumferential immobilization of fresh and displaced upper/lower extremity fractures, post-op orthopedic casts, and custom functional bracing.',
        'how_it_works': 'Briefly immersing roll in ambient water initiates clean exothermic polyurethane cross-linking into a ventilated, lightweight, moisture-resistant rigid cast shell.',
        'dosage_information': 'Don disposable gloves, apply stockinette & cast padding smoothly, submerge tape roll 3–5 seconds in water (~21–24°C), wrap with 50% overlap without excess tension, and mold.',
        'precautions': 'Use nitrile gloves during application (uncured resin adheres to skin). Avoid excessive pull tension to prevent compartment compression.',
        'storage': 'Keep sealed pouches intact below 25°C; use immediately once opened.',
    },
    {
        'name': 'POP Bandage',
        'seo_base': 'POP_Bandage',
        'generic_name': 'Fast-Setting Calcium Sulfate Leno-Weave Cotton Plaster of Paris Bandage',
        'composition': 'Finely ground medical hemihydrate calcium sulfate plaster uniformly bonded onto high-twist 100% bleached cotton leno-weave gauze bandage rolls.',
        'form': 'Plaster of Paris Bandage',
        'route': 'Fracture Immobilization',
        'strength': '10 cm / 15 cm x 2.7 m (Fast Set 2–4 min)',
        'pack_size': 'Box of 12 Individually Wrapped Rolls',
        'drug_type': 'Orthopedic Plaster Casting Bandage',
        'overview': 'Creamy fast-setting cotton leno-weave Plaster of Paris (POP) casting bandage engineered for effortless smooth molding over bony prominences with minimal powder loss during dipping.',
        'uses': 'Initial emergency trauma back-slab splinting, clubfoot Ponseti serial casting, fracture reduction molding, and orthopedic limb immobilization.',
        'how_it_works': 'Immersion converts calcium sulfate hemihydrate cleanly into interlocking crystalline dihydrate gypsum plaster with smooth creamy workability.',
        'dosage_information': 'Submerge roll at 45 degrees in lukewarm water (~20–25°C) until bubbling stops, gently squeeze ends inward, wrap smoothly over cotton cast padding, and polish surface.',
        'precautions': 'Avoid excessively hot dipping water (>30°C) which increases setting exotherm and skin burn risk; keep dry cast away from moisture.',
        'storage': 'Store strictly dry in sealed moisture-proof packaging.',
    },
    {
        'name': 'Orthopedic Traction Kits',
        'seo_base': 'Orthopedic_Traction_Kits',
        'generic_name': 'Non-Invasive Skin Traction Foam Boot/Stirrup, Spreader Bar & Cord Kit',
        'composition': 'Ventilated medical foam skin-traction stirrup wrap with non-slip adhesive/Velcro straps, contoured high-strength polymer spreader bar, braided traction cord with metal S-hooks, and elastic crepe bandage.',
        'form': 'Skin Traction Kit',
        'route': 'Fracture Management',
        'strength': 'Adult Universal Skin Traction Kit',
        'pack_size': '1 Complete Sterile Kit Set (10 / Carton)',
        'drug_type': 'Orthopedic Trauma & Traction Set',
        'overview': 'Complete non-invasive Buck/Bryant orthopedic skin traction kit providing atraumatic temporary limb alignment, muscle spasm relief, and pre-operative femoral shaft fracture stabilization.',
        'uses': 'Temporary stabilization of femoral shaft, intertrochanteric hip fractures, acetabular trauma, and congenital hip dysplasia prior to surgery.',
        'how_it_works': 'Transmits balanced traction weights smoothly through soft foam leg cuffs, spreader bar, and cord pulley without skeletal pins.',
        'dosage_information': 'Pad malleoli carefully before securing foam stirrup straps evenly along lower leg, wrap outer elastic bandage snug not tight, attach cord and hang ordered weight.',
        'precautions': 'Regularly inspect dorsal pedal pulse, peroneal nerve sensation, and heel pressure areas; do not exceed maximum 4.5 kg skin-traction load.',
        'storage': 'Store dry in clean trauma orthopedic supply area.',
    },
    {
        'name': 'CPM Machines',
        'seo_base': 'CPM_Machines',
        'generic_name': 'Motorized Continuous Passive Motion (CPM) Lower-Limb Knee Rehabilitation Unit',
        'composition': 'Medical powder-coated silent motor chassis driving articulated anodized thigh/calf rails with soft washable navy support pads, adjustable foot stirrup cradle, and corded digital pendant controller.',
        'form': 'CPM Rehabilitation Machine',
        'route': 'Post-Op Physiotherapy',
        'strength': 'ROM -10° Extension to 120° Flexion / Universal Length',
        'pack_size': '1 Complete Clinical Unit with Hand Pendant',
        'drug_type': 'Electromedical Physiotherapy Equipment',
        'overview': 'Precision motorized hospital Continuous Passive Motion (CPM) knee therapy device designed to gently flex and extend the knee joint continuously after surgery to restore range of motion.',
        'uses': 'Immediate post-operative rehabilitation after Total Knee Arthroplasty (TKR), ACL/PCL repair, intra-articular fracture fixation, and synovectomy.',
        'how_it_works': 'Rhythmic gentle cyclic joint movement promotes synovial fluid nutrition, limits peri-articular adhesions/stiffness, and reduces post-op swelling.',
        'dosage_information': 'Align patient anatomical hip-knee-ankle centers cleanly with machine hinge joints, set ordered initial flexion arc (e.g., 0°–45°), and advance per physiotherapist protocol.',
        'precautions': 'Check leg alignment and patient comfort continuously; press emergency stop button immediately if sharp pain or resistance occurs.',
        'storage': 'Keep covered upright on level floor in dry physiotherapy ward.',
    },
    {
        'name': 'Hospital Beds',
        'seo_base': 'Hospital_Beds',
        'generic_name': 'Electric 5-Function ICU & Orthopedic Clinical Semi-Fowler Hospital Bed',
        'composition': 'Epoxy-coated heavy-duty perforated steel mattress deck, quiet Linak-class linear actuators (backrest, knee-break, height, Trendelenburg), removable white-blue ABS boards, 4 split safety rails, and 125 mm central-locking castors.',
        'form': 'Electric Clinical Hospital Bed',
        'route': 'Inpatient Orthopedic & ICU Care',
        'strength': 'Load Capacity 250 kg / Multi-Position Electric Control',
        'pack_size': '1 Complete Hospital Bed Frame Assembly',
        'drug_type': 'Clinical Ward & ICU Furniture',
        'overview': 'Heavy-duty electric clinical orthopedic and ICU hospital bed featuring intuitive hand-pendant profiling, split collapsible safety guard rails, and central braking castors for effortless nursing ergonomics.',
        'uses': 'Inpatient orthopedic wards, post-operative joint recovery rooms, intensive care units (ICU), and high-dependency long-term care nursing.',
        'how_it_works': 'Synchronized silent motorized actuators elevate backrest, knee gatch, and bed height smoothly while reducing caregiver lifting strain and patient shear friction.',
        'dosage_information': 'Lock central foot brake before patient admission; set backrest/knee angles cleanly via pendant and raise side rails for patient safety.',
        'precautions': 'Keep mattress cables and tubing clear of scissor-lift actuators while adjusting bed height or tilt.',
        'storage': 'Deploy on level clinical floor with battery backup plugged into grounded AC outlet.',
    },
    {
        'name': 'Medical Air Mattresses',
        'seo_base': 'Medical_Air_Mattresses',
        'generic_name': 'Alternating Pressure Tubular Anti-Decubitus Medical Air Mattress & Pump System',
        'composition': 'Heavy-duty medical-grade waterproof nylon/PVC ripple tubular alternating air cell overlay connected by dual non-kink air hoses to an ultra-quiet variable-pressure electric air compressor pump.',
        'form': 'Alternating Air Mattress System',
        'route': 'Pressure Ulcer Prevention',
        'strength': '7.5 L/min Pump / 30–120 mmHg / 135 kg Capacity',
        'pack_size': '1 Inflated Overlay Pad + Compressor Pump + Repair Kit',
        'drug_type': 'Patient Care & Pressure Relief Equipment',
        'overview': 'Clinical alternating-pressure medical air mattress system engineered to prevent and manage pressure ulcers (bedsores) by sequentially inflating and deflating paired air cells in steady cycles.',
        'uses': 'Immobilized orthopedic fracture patients, elderly bedridden care, ICU nursing, spinal injury recovery, and stage I–II decubitus ulcer prophylaxis.',
        'how_it_works': 'Twin air channels alternate pressure every ~6–12 minutes under bony prominences, continuously restoring capillary blood flow across sacrum, heels, and scapulae.',
        'dosage_information': 'Lay mattress flat over standard hospital mattress with hoses at foot end, inflate fully on max setting (~20 min), then dial pump weight setting to patient body weight.',
        'precautions': 'Avoid sharp pins or pointed instruments near PVC air cells; verify hand-check (~2 finger clearance) under sacrum when supine.',
        'storage': 'Clean with mild disinfectant, deflate completely, and store folded in cool dry carton.',
    },
]


class Command(BaseCommand):
    help = 'Register all 17 AI-generated Orthopedic Products (images + Medicine + CategoryImage) cleanly without duplicating existing products.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--images-dir',
            type=str,
            required=True,
            help='Directory containing processed 1000x1000 studio PNG images named <seo_base>.png'
        )

    def _save_product_images(self, src_png: Path, seo_base: str, med_dir: Path, cat_img_dir: Path):
        with Image.open(src_png) as im:
            rgb_im = im.convert('RGB')
            if rgb_im.size != (1000, 1000):
                rgb_im = rgb_im.resize((1000, 1000), Image.Resampling.LANCZOS)

            dest_png = med_dir / f'{seo_base}.png'
            dest_jpg = cat_img_dir / f'{seo_base}.jpg'
            dest_webp = cat_img_dir / f'{seo_base}.webp'

            rgb_im.save(dest_png, 'PNG', optimize=True)
            rgb_im.save(dest_jpg, 'JPEG', quality=93, optimize=True)
            rgb_im.save(dest_webp, 'WEBP', quality=90, method=6)

        return hashlib.sha256(dest_webp.read_bytes()).hexdigest(), dest_webp.stat().st_size

    def _upsert_medicine_and_links(self, item: dict, category: HealthCategory, manufacturer: Manufacturer, sha256: str, webp_size: int):
        seo_base = item['seo_base']
        slug = slugify(item['name'])
        med = Medicine.objects.filter(slug=slug).first() or Medicine.objects.filter(name__iexact=item['name']).first()
        is_new = med is None

        defaults = {
            'name': item['name'],
            'slug': slug,
            'generic_name': item['generic_name'],
            'composition': item['composition'],
            'form': item['form'],
            'route': item['route'],
            'strength': item['strength'],
            'pack_size': item['pack_size'],
            'drug_type': item['drug_type'],
            'manufacturer': manufacturer,
            'category': category,
            'description': item['overview'],
            'overview': item['overview'],
            'uses': item['uses'],
            'how_it_works': item['how_it_works'],
            'dosage_information': item['dosage_information'],
            'precautions': item['precautions'],
            'storage': item['storage'],
            'prescription_required': False,
            'is_active': True,
            'source_name': 'PRC Surgical B2B Orthopedic Catalog / ISO 13485 Standards',
            'source_url': 'https://dailymed.nlm.nih.gov/',
        }

        if is_new:
            med = Medicine.objects.create(**defaults)
        else:
            for k, v in defaults.items():
                setattr(med, k, v)
            med.save()

        if not med.categories.filter(id=category.id).exists():
            med.categories.add(category)

        rel_med_png = f'medicines/{seo_base}.png'
        med_img = med.images.filter(is_primary=True).first()
        if med_img:
            if str(med_img.image) != rel_med_png:
                med_img.image = rel_med_png
                med_img.save(update_fields=['image'])
        else:
            MedicineImage.objects.create(medicine=med, image=rel_med_png, is_primary=True)

        rel_cat_webp = f'category_images/orthopedic-products/{seo_base}.webp'
        ci = CategoryImage.objects.filter(medicine=med, category=category).first() or CategoryImage.objects.filter(image_hash=sha256).first()
        if ci:
            ci.category = category
            ci.medicine = med
            ci.image = rel_cat_webp
            ci.image_hash = sha256
            ci.file_name = f'{seo_base}.webp'
            ci.file_size = webp_size
            ci.is_primary = True
            ci.is_active = True
            ci.save()
        else:
            ci = CategoryImage.objects.create(
                category=category,
                medicine=med,
                image=rel_cat_webp,
                image_hash=sha256,
                file_name=f'{seo_base}.webp',
                file_size=webp_size,
                is_primary=True,
                is_active=True,
            )
        if not ci.categories.filter(id=category.id).exists():
            ci.categories.add(category)

        return is_new, rel_cat_webp

    def handle(self, *args, **options):
        images_dir = Path(options['images_dir'])
        if not images_dir.exists():
            self.stderr.write(self.style.ERROR(f'Images directory not found: {images_dir}'))
            return

        category = HealthCategory.objects.get(slug='orthopedic-products')
        manufacturer, _ = Manufacturer.objects.get_or_create(
            name='PRC Surgical Devices',
            defaults={'slug': 'prc-surgical-devices'}
        )

        med_dir = Path(settings.MEDIA_ROOT) / 'medicines'
        cat_img_dir = Path(settings.MEDIA_ROOT) / 'category_images' / 'orthopedic-products'
        med_dir.mkdir(parents=True, exist_ok=True)
        cat_img_dir.mkdir(parents=True, exist_ok=True)

        created_count = 0
        updated_count = 0
        missing_images = []

        for item in ORTHOPEDIC_PRODUCTS_CATALOG:
            src_png = images_dir / f'{item["seo_base"]}.png'
            if not src_png.exists():
                missing_images.append(str(src_png))
                continue

            sha256, webp_size = self._save_product_images(src_png, item['seo_base'], med_dir, cat_img_dir)
            is_new, rel_cat_webp = self._upsert_medicine_and_links(item, category, manufacturer, sha256, webp_size)
            created_count += int(is_new)
            updated_count += int(not is_new)
            self.stdout.write(f'OK: {item["name"]} -> {rel_cat_webp}')

        clear_catalog_cache()
        if missing_images:
            self.stderr.write(self.style.WARNING(f'Missing {len(missing_images)} images: {missing_images}'))
        total_active = Medicine.objects.filter(category=category, is_active=True).count()
        self.stdout.write(self.style.SUCCESS(
            f'Done! Created={created_count}, Updated={updated_count}, Total Orthopedic Products={total_active}'
        ))
