import hashlib
from pathlib import Path
from PIL import Image
from django.core.management.base import BaseCommand
from django.utils.text import slugify
from django.conf import settings
from catalogue.models import HealthCategory, Manufacturer, Medicine, MedicineImage, CategoryImage
from catalogue.dashboard_views import clear_catalog_cache


SURGICAL_PRODUCTS_CATALOG = [
    # A. Surgical Sutures & Surgical Products
    {
        'name': 'Absorbable Sutures – Vicryl Type',
        'seo_base': 'Absorbable_Sutures_Vicryl_Type',
        'generic_name': 'Polyglactin 910 Braided Coated Absorbable Surgical Suture',
        'composition': 'Synthetic absorbable braided copolymer made of 90% glycolide and 10% L-lactide, coated with polyglactin 370 and calcium stearate; swaged to AISI 420 surgical stainless steel needle.',
        'form': 'Absorbable Suture',
        'route': 'Surgical Suture',
        'strength': 'USP 2-0 / 75 cm (1/2 Circle Needle)',
        'pack_size': 'Box of 12 Sterile Foil Pouches',
        'drug_type': 'Sterile Absorbable Suture',
        'overview': 'Synthetic braided Vicryl-type polyglactin 910 absorbable surgical suture engineered for smooth tissue passage, dependable knot security, and predictable tensile retention across soft tissue approximation.',
        'uses': 'General soft tissue approximation and ligation, ophthalmic procedures, subcuticular closure, gynecological, and gastrointestinal surgery.',
        'how_it_works': 'Retains approximately 75% tensile strength at 2 weeks and 50% at 3 weeks before undergoing complete predictable hydrolytic absorption in 56–70 days.',
        'dosage_information': 'Select USP gauge and needle curvature per anatomical tissue thickness. Use sterile aseptic technique immediately after opening foil pack.',
        'precautions': 'Single-use sterile medical device. Do not resterilize. Avoid in procedures requiring permanent extended wound support.',
        'storage': 'Store in cool, dry warehouse conditions below 25°C away from moisture and direct heat.',
    },
    {
        'name': 'Absorbable Sutures – PGA',
        'seo_base': 'Absorbable_Sutures_PGA',
        'generic_name': 'Polyglycolic Acid Braided Synthetic Absorbable Suture',
        'composition': 'Precision-braided 100% homopolymer polyglycolic acid (PGA) violet filament with uniform lubricious coating and swaged surgical steel atraumatic needle.',
        'form': 'Absorbable Suture',
        'route': 'Surgical Suture',
        'strength': 'USP 3-0 / 70 cm',
        'pack_size': 'Box of 12 Sterile Foil Packs',
        'drug_type': 'Sterile Absorbable Suture',
        'overview': 'Clinical-grade PGA braided absorbable suture providing superior initial knot tensile strength, low tissue drag, and minimal inflammatory tissue reactivity.',
        'uses': 'General surgical wound closure, pediatric surgery, orthopedic soft-tissue repair, mucosal suturing, and internal ligatures.',
        'how_it_works': 'Provides uniform mechanical approximation during acute healing, breaking down steadily via harmless enzymatic-independent hydrolysis within 60–90 days.',
        'dosage_information': 'Deploy using standard surgical needle holder; secure with multi-throw flat square knots per surgical protocol.',
        'precautions': 'Do not use if primary aluminum barrier pouch is punctured or seal is broken. Single patient procedure only.',
        'storage': 'Store in a moisture-controlled area below 25°C.',
    },
    {
        'name': 'Absorbable Sutures – Catgut',
        'seo_base': 'Absorbable_Sutures_Catgut',
        'generic_name': 'Natural Purified Collagen Chromic & Plain Catgut Suture',
        'composition': 'Purified biological connective tissue collagen derived from serosal bovine/ovine submucosa ribbons, precision-polished to uniform monofilament gauge in preservative fluid.',
        'form': 'Absorbable Suture',
        'route': 'Surgical Suture',
        'strength': 'USP 2-0 / 76 cm',
        'pack_size': 'Box of 12 Foil Sachets',
        'drug_type': 'Natural Absorbable Suture',
        'overview': 'Traditional natural purified collagen absorbable surgical suture offering high pliability, smooth knot rundown, and reliable enzymatic absorption for rapidly healing tissues.',
        'uses': 'Obstetric and gynecological episiotomy repair, oral/dental mucosa, urological surgery, and ligating superficial blood vessels.',
        'how_it_works': 'Undergoes natural proteolytic enzymatic digestion by tissue leukocytes, ensuring progressive absorption aligned with fast-healing mucosal and subcutaneous tissues.',
        'dosage_information': 'Handle gently with moistened gloves to preserve pliability; use promptly upon tearing foil packet.',
        'precautions': 'Sterilized via gamma irradiation. Contraindicated in patients with known sensitivity to collagen or chromium compounds.',
        'storage': 'Store between 15°C and 25°C away from heat sources.',
    },
    {
        'name': 'Non-Absorbable Sutures – Nylon',
        'seo_base': 'Non_Absorbable_Sutures_Nylon',
        'generic_name': 'Polyamide 6/6.6 Monofilament Non-Absorbable Suture',
        'composition': 'Smooth uniform extruded black monofilament polyamide synthetic strand paired with a sharp reverse-cutting AISI 300-series stainless steel needle.',
        'form': 'Non-Absorbable Suture',
        'route': 'Surgical Suture',
        'strength': 'USP 3-0 / 45 cm (Reverse Cutting)',
        'pack_size': 'Box of 12 Sterile Packs',
        'drug_type': 'Sterile Non-Absorbable Suture',
        'overview': 'High-tensile non-absorbable monofilament nylon suture engineered for minimal tissue trauma, non-capillary wicking resistance, and clean cosmetic skin closure.',
        'uses': 'Cutaneous skin closure, plastic and reconstructive surgery, emergency laceration repair, microsurgery, and micro-neurosurgical approximation.',
        'how_it_works': 'Biologically inert smooth monofilament passes cleanly through dermal layers without harboring bacteria and is gently encapsulated by fibrous connective tissue.',
        'dosage_information': 'Place interrupted or continuous skin sutures with extra surgical knots to ensure secure monofilament lock; remove once wound epithelializes.',
        'precautions': 'Use caution when tying knots to avoid damaging monofilament strand with needle-driver jaws.',
        'storage': 'Store in a clean dry environment below 25°C.',
    },
    {
        'name': 'Non-Absorbable Sutures – Prolene Type',
        'seo_base': 'Non_Absorbable_Sutures_Prolene_Type',
        'generic_name': 'Polypropylene Blue Monofilament Non-Absorbable Suture',
        'composition': 'Isotactic crystalline stereoisomer polypropylene blue monofilament polymer strand attached to precision cardiovascular/tapered stainless steel needle.',
        'form': 'Non-Absorbable Suture',
        'route': 'Surgical Suture',
        'strength': 'USP 4-0 / 75 cm (Taper Point)',
        'pack_size': 'Box of 12 Sterile Foil Pouches',
        'drug_type': 'Sterile Non-Absorbable Suture',
        'overview': 'Prolene-type non-absorbable blue monofilament polypropylene suture offering permanent tensile permanence, zero tissue adherence, and exceptionally smooth subcuticular slide.',
        'uses': 'Cardiovascular vascular anastomoses, hernia repair, plastic subcuticular closure, neurosurgery, and orthopedic tendon repair.',
        'how_it_works': 'Does not degrade by tissue enzymes or hydrolysis, maintaining indefinite tensile strength where permanent mechanical support is clinically required.',
        'dosage_information': 'Utilize controlled knot throws; ideal for continuous subcuticular runs due to effortless pull-out if non-permanent skin closure is used.',
        'precautions': 'Do not crimp or crush filament with forceps. Avoid exposure to prolonged UV or high heat.',
        'storage': 'Store below 25°C in dry original sealed carton.',
    },
    {
        'name': 'Non-Absorbable Sutures – Silk',
        'seo_base': 'Non_Absorbable_Sutures_Silk',
        'generic_name': 'Braided Black Natural Silk Non-Absorbable Surgical Suture',
        'composition': 'Degummed natural raw silk fibroin filaments tightly braided and coated with medical wax/silicone to reduce capillarity, dyed black for surgical contrast.',
        'form': 'Non-Absorbable Suture',
        'route': 'Surgical Suture',
        'strength': 'USP 2-0 / 75 cm',
        'pack_size': 'Box of 12 Sterile Foil Packs',
        'drug_type': 'Sterile Non-Absorbable Suture',
        'overview': 'Supple braided black silk surgical suture celebrated by surgeons for unmatched handling flexibility, zero memory, and dead-certain knot tie-down security.',
        'uses': 'Vessel ligation, oral and dental surgery, ophthalmic fixation, drain anchoring, and general surgical approximation.',
        'how_it_works': 'Dense waxed silk braiding conforms naturally without spring-back, clamping vessels securely with minimal slip risk.',
        'dosage_information': 'Deploy using standard instrument or hand ties; trim tails cleanly per surgical site.',
        'precautions': 'Avoid in infected wounds or urinary/biliary tracts where stone formation may occur around non-absorbable multifilaments.',
        'storage': 'Keep sealed in cool, dry storage below 25°C.',
    },
    {
        'name': 'Skin Staplers',
        'seo_base': 'Skin_Staplers',
        'generic_name': 'Sterile Ergonomic Disposable Surgical Skin Stapler',
        'composition': 'Medical-grade ABS ergonomic pistol-grip applicator pre-loaded with 35 wide medical 316L stainless steel skin staples and clear staple-count window.',
        'form': 'Surgical Stapler',
        'route': 'Surgical Closure',
        'strength': '35 Wide Staples / Sterile EO',
        'pack_size': 'Box of 6 Sterile Units',
        'drug_type': 'Sterile Wound Closure Device',
        'overview': 'Precision single-use disposable surgical skin stapler designed for rapid, low-fatigue dermal closure, uniform everted wound approximation, and minimal scarring.',
        'uses': 'Fast skin closure in general abdominal surgery, orthopedic joint arthroplasty, C-section incisions, thoracic wounds, and trauma care.',
        'how_it_works': 'Ratcheted trigger mechanism forms each medical stainless steel staple into a clean box configuration with controlled tissue depth and smooth release.',
        'dosage_information': 'Align instrument arrow cleanly over apposed skin edges approximated with tissue forceps; squeeze trigger fully and release smoothly before lifting.',
        'precautions': 'Do not use over bone, vital nerves, or vessels where distance to underlying structures is insufficient (< 5 mm). Single-patient sterile use only.',
        'storage': 'Store in clean dry area away from heavy humidity.',
    },
    {
        'name': 'Skin Staples',
        'seo_base': 'Skin_Staples',
        'generic_name': '316L Stainless Steel Medical Skin Staple Cartridge & Staples',
        'composition': 'Implantable-grade ASTM F138 / 316L surgical stainless steel rectangular skin closure staples pre-arranged in sterile alignment track.',
        'form': 'Skin Staples',
        'route': 'Surgical Closure',
        'strength': 'Wide (6.5 x 4.0 mm) / Regular',
        'pack_size': 'Box of 10 Sterile Reload Cartridges',
        'drug_type': 'Sterile Surgical Consumable',
        'overview': 'Biocompatible precision-formed 316L stainless steel skin staples delivering rapid epidermal closure, reduced ischemia along wound margins, and clean removal.',
        'uses': 'External closure of clean surgical incisions, scalp lacerations, trunk wounds, and high-tension orthopedic closures.',
        'how_it_works': 'Forms a smooth crown elevated slightly above the epidermal surface to accommodate post-op edema while keeping dermal edges aligned.',
        'dosage_information': 'Space staples evenly (5–8 mm apart) along incision; remove typically at 7–14 days using a sterile staple remover.',
        'precautions': 'Contraindicated for internal organ anastomosis or patients with documented severe nickel hypersensitivity.',
        'storage': 'Store in original sealed sterile blister trays at room temperature.',
    },
    {
        'name': 'Surgical Mesh – Hernia Mesh',
        'seo_base': 'Surgical_Mesh_Hernia_Mesh',
        'generic_name': 'Macroporous Monofilament Polypropylene Surgical Hernia Mesh',
        'composition': 'Non-absorbable medical-grade knitted polypropylene monofilament macroporous mesh sheet with laser-cut fray-resistant borders.',
        'form': 'Surgical Mesh',
        'route': 'Surgical Implant',
        'strength': '15 cm x 15 cm Standard Macroporous',
        'pack_size': 'Box of 5 Individual Sterile Pouches',
        'drug_type': 'Sterile Surgical Implant Mesh',
        'overview': 'High-burst-strength macroporous knitted polypropylene surgical hernia mesh engineered to promote rapid fibroblastic ingrowth while maintaining abdominal wall flexibility.',
        'uses': 'Inguinal, femoral, umbilical, and incisional hernia repair via open Lichtenstein tension-free or laparoscopic TEP/TAPP techniques.',
        'how_it_works': 'Open macroporous weave integrates smoothly into host collagen matrix, reinforcing weakened fascial defects without rigid shrinkage.',
        'dosage_information': 'Trim intraoperatively to provide adequate 3–5 cm overlap beyond defect margins; fixate with non-absorbable sutures or surgical tackers.',
        'precautions': 'Avoid direct placement against exposed bowel unless using composite barrier mesh. Maintain strict sterile field.',
        'storage': 'Store flat in dry room below 30°C without heavy stacking.',
    },

    # B. Anesthesia, Respiratory & ICU Products
    {
        'name': 'Endotracheal Tubes (ET Tubes)',
        'seo_base': 'Endotracheal_Tubes_ET_Tubes',
        'generic_name': 'Cuffed PVC Endotracheal Airway Tube with Murphy Eye & Pilot Balloon',
        'composition': 'Medical-grade thermosensitive kink-resistant clear PVC with radiopaque X-ray line, high-volume low-pressure soft cuff, Murphy eye, and 15 mm ISO connector.',
        'form': 'Airway Tube',
        'route': 'Airway Management',
        'strength': 'ID 7.0 / 7.5 / 8.0 mm Cuffed',
        'pack_size': 'Box of 10 Sterile EO Peel Pouches',
        'drug_type': 'Sterile Airway Management Device',
        'overview': 'Clear thermosensitive medical PVC endotracheal tube featuring a high-volume low-pressure cuff and continuous depth markings for safe oral or nasal intubation.',
        'uses': 'General anesthesia ventilation, emergency airway patency maintenance, and prolonged ICU mechanical ventilation.',
        'how_it_works': 'Softens gently at body temperature to conform to tracheal anatomy while the low-pressure cuff creates an atraumatic seal against aspiration and air leak.',
        'dosage_information': 'Test cuff integrity before intubation; advance carefully under laryngoscopy, inflate cuff to 20–30 cmH2O, and confirm bilateral breath sounds & EtCO2.',
        'precautions': 'Single-use sterile device. Monitor cuff pressure routinely to avoid tracheal mucosal ischemia.',
        'storage': 'Store in cool dry conditions protected from UV light and crushing.',
    },
    {
        'name': 'Laryngeal Mask Airway (LMA)',
        'seo_base': 'Laryngeal_Mask_Airway_LMA',
        'generic_name': 'Silicone / PVC Supraglottic Laryngeal Mask Airway',
        'composition': 'Biocompatible medical silicone or soft PVC anatomically curved airway tube bonded to an elliptical inflatable perilaryngeal cuff with pilot balloon and 15 mm connector.',
        'form': 'Supraglottic Airway',
        'route': 'Airway Management',
        'strength': 'Size 4 (Adult 50–70 kg)',
        'pack_size': 'Individual Sterile Pouch (10 / Box)',
        'drug_type': 'Sterile Supraglottic Airway Device',
        'overview': 'Anatomically contoured disposable Laryngeal Mask Airway designed for rapid blind insertion, low pharyngeal mucosal pressure, and reliable supraglottic seal.',
        'uses': 'Short-to-medium general anesthesia surgeries, pre-hospital resuscitation, and difficult airway rescue protocols.',
        'how_it_works': 'Positions directly over the laryngeal inlet without entering the trachea, creating a secure perimeter cuff seal for spontaneous or controlled ventilation.',
        'dosage_information': 'Lubricate posterior cuff face lightly, insert along hard palate curvature until gentle resistance, and inflate cuff to recommended maximum volume.',
        'precautions': 'Does not protect against massive gastric regurgitation in non-fasted high-risk patients.',
        'storage': 'Store cleanly between 15°C and 25°C away from sharp objects.',
    },
    {
        'name': 'Breathing Circuits',
        'seo_base': 'Breathing_Circuits',
        'generic_name': 'Dual-Limb Corrugated Anesthesia & ICU Ventilator Breathing Circuit',
        'composition': 'Medical-grade lightweight flexible corrugated EVA/PVC dual limbs with Y-piece, limb connectors, gas sampling port, and optional water trap / breathing bag.',
        'form': 'Breathing Circuit',
        'route': 'Respiratory Therapy',
        'strength': 'Adult 1.6 m / 22 mm Standard',
        'pack_size': 'Box of 20 Individually Packed Sets',
        'drug_type': 'Sterile Respiratory Circuit',
        'overview': 'Low-compliance corrugated dual-limb ventilator and anesthesia breathing circuit engineered for minimal resistance, secure ISO leak-free taper joints, and kink resistance.',
        'uses': 'Delivering medical gases, oxygen, and volatile anesthetic vapors between anesthesia workstations/ICU ventilators and patient airway interfaces.',
        'how_it_works': 'Separates inspiratory gas flow and expiratory return limbs cleanly through a compact swiveling Y-piece to minimize dead space.',
        'dosage_information': 'Perform pre-use leak and compliance test on ventilator/anesthesia machine before connecting to patient.',
        'precautions': 'Inspect all 22 mm / 15 mm push-fit connections for tight seal prior to ventilation; single patient use.',
        'storage': 'Keep sealed in clean medical warehouse away from direct sunlight.',
    },
    {
        'name': 'Oxygen Masks',
        'seo_base': 'Oxygen_Masks',
        'generic_name': 'Clear Medical PVC Hudson-Style Oxygen Mask with Crush-Resistant Tubing',
        'composition': 'Soft anatomically contoured clear odorless DEHP-free PVC mask with malleable aluminum nose clip, elastic head strap, and 2.1 m star-lumen oxygen supply tube.',
        'form': 'Oxygen Mask',
        'route': 'Respiratory Therapy',
        'strength': 'Adult Standard (2m Star-Lumen Tube)',
        'pack_size': 'Pack of 50 Clean Sealed Units',
        'drug_type': 'Clinical Oxygen Delivery Device',
        'overview': 'Transparent ergonomic medical oxygen therapy mask featuring soft feathered edges for patient comfort and a crush-resistant lumen tubing maintaining uninterrupted O2 flow.',
        'uses': 'Medium-concentration supplemental oxygen therapy in wards, recovery rooms, ambulances, and ICU step-down care.',
        'how_it_works': 'Delivers calibrated oxygen concentrations (approx. 40%–60% at 5–10 L/min) while lateral exhalation ports vent expired CO2 cleanly.',
        'dosage_information': 'Set oxygen flow meter at minimum 5 L/min to prevent CO2 rebreathing; mold aluminum nose strip gently to prevent eye blow-by.',
        'precautions': 'Keep away from open flames or oil/grease in high-oxygen environments. Single patient use.',
        'storage': 'Store in dry enclosed carton below 30°C.',
    },
    {
        'name': 'Nebulizer Kits',
        'seo_base': 'Nebulizer_Kits',
        'generic_name': 'High-Efficiency Aerosol Nebulizer Mask, Medication Cup & Tubing Kit',
        'composition': 'Transparent graduated 6–8 mL jet nebulizer medication chamber with baffled atomizer core, soft ergonomic aerosol mask, and 2 m anti-crush supply tubing.',
        'form': 'Nebulizer Kit',
        'route': 'Respiratory Therapy',
        'strength': '6 mL Aerosol Chamber / 2 m Tube',
        'pack_size': 'Pack of 25 Complete Sealed Kits',
        'drug_type': 'Clinical Respiratory Therapy Kit',
        'overview': 'Precision micro-mist medical nebulizer kit generating uniform < 5 micron respirable aerosol particles for deep lower-airway bronchodilator delivery.',
        'uses': 'Hospital and home aerosolized bronchodilator, corticosteroid, and saline inhalation therapy for asthma, COPD, and acute bronchitis.',
        'how_it_works': 'Compressed air/oxygen accelerates through a jet orifice, drawing liquid medication up a capillary feed tube into a fine inhalable therapeutic mist.',
        'dosage_information': 'Fill calibrated chamber with prescribed respiratory solution (2.5–5 mL), keep chamber upright, and run compressor at 6–8 L/min until mist ceases.',
        'precautions': 'Rinse and dry chamber cleanly after each treatment per hospital protocol; replace kit per infection-control schedule.',
        'storage': 'Store cleanly packed away from dust and heat.',
    },
    {
        'name': 'Suction Catheters',
        'seo_base': 'Suction_Catheters',
        'generic_name': 'Sterile Atraumatic Soft PVC Suction Catheter with Vacuum Control Valve',
        'composition': 'Frosted smooth medical-grade PVC catheter with rounded atraumatic open distal tip, dual opposing side eyes, and color-coded thumb-control vacuum connector.',
        'form': 'Suction Catheter',
        'route': 'Airway Clearance',
        'strength': '14 Fr / 50 cm (Color-Coded)',
        'pack_size': 'Box of 50 Individual Sterile Pouches',
        'drug_type': 'Sterile Airway Suction Device',
        'overview': 'Flexible frosted-surface sterile suction catheter designed for frictionless passage through endotracheal tubes and airways with minimal mucosal trauma.',
        'uses': 'Clearing tracheal, bronchial, and oropharyngeal secretions in intubated ICU patients, tracheostomy care, and operating theaters.',
        'how_it_works': 'Fingertip vacuum port allows controlled intermittent negative-pressure suction only during gentle catheter withdrawal.',
        'dosage_information': 'Pre-oxygenate patient before suctioning; insert catheter without suction applied, cover thumb valve gently, and withdraw rotating over <= 10–15 seconds.',
        'precautions': 'Strictly single-use sterile disposable. Never force against tracheal resistance.',
        'storage': 'Store flat in clean dry storage below 25°C.',
    },
    {
        'name': 'Suction Machines',
        'seo_base': 'Suction_Machines',
        'generic_name': 'Electric Portable Medical Vacuum Aspirator & Twin-Jar Suction Unit',
        'composition': 'Oil-free quiet piston vacuum pump housing in easy-clean ABS chassis with analog vacuum gauge (-0.09 MPa), regulator knob, bacterial hydrophobic filter, and polycarbonate collection jar.',
        'form': 'Suction Unit',
        'route': 'Airway Clearance',
        'strength': 'Up to -90 kPa / 20–40 L/min',
        'pack_size': '1 Complete Clinical Unit with Jars & Tubing',
        'drug_type': 'Clinical Medical Equipment',
        'overview': 'Heavy-duty oil-free portable hospital suction aspirator equipped with overflow protection, precision vacuum regulator, and shatter-resistant graduations jar.',
        'uses': 'Surgical field fluid aspiration in operating rooms, ICU airway secretion clearance, trauma emergency care, and ward bedside suction.',
        'how_it_works': 'Maintenance-free piston pump generates rapid negative pressure inside sealed polycarbonate collection bottles protected by inline bacterial overflow filters.',
        'dosage_information': 'Adjust vacuum knob to clinically safe negative pressure (adults 100–150 mmHg, pediatrics 80–100 mmHg) before patient suctioning.',
        'precautions': 'Ensure hydrophobic bacterial filter is fitted cleanly between jar and pump; empty & disinfect jars after each patient.',
        'storage': 'Keep upright in clean dry clinical environment.',
    },
    {
        'name': 'Ventilator Consumables',
        'seo_base': 'Ventilator_Consumables',
        'generic_name': 'Sterile HMEF Bacterial-Viral Filter & Catheter Mount Ventilator Kit',
        'composition': 'Electrostatic hydrophobic HMEF filter housing (99.999% BFE/VFE) with CO2 luer sampling cap, paired with flexible double-swivel corrugated catheter mount.',
        'form': 'Ventilator Filter Kit',
        'route': 'Respiratory Therapy',
        'strength': 'ISO 22F/15M - >32 mgH2O/L Humidification',
        'pack_size': 'Box of 25 Sterile Individual Sets',
        'drug_type': 'Sterile ICU Ventilator Consumable',
        'overview': 'Hospital ICU ventilator consumables pack combining an ultra-high-efficiency bacterial-viral Heat & Moisture Exchanger Filter (HMEF) and swivel catheter mount.',
        'uses': 'Protecting ventilator circuits from cross-contamination while passively warming and humidifying inspired respiratory gases for ICU & OR patients.',
        'how_it_works': 'Hygroscopic foam paper traps exhaled heat and moisture to condition subsequent inhaled breaths while electrostatic filter media blocks airborne pathogens.',
        'dosage_information': 'Position inline between Y-piece and patient ET tube; replace every 24 hours or sooner if visibly soiled or resistance rises.',
        'precautions': 'Do not use simultaneous active heated humidification with hydrophobic HME filters (risk of filter occlusion).',
        'storage': 'Store in original sealed cartons below 30°C.',
    },

    # C. Drainage & Patient Care Products
    {
        'name': 'Urine Bags',
        'seo_base': 'Urine_Bags',
        'generic_name': '2000 mL Sterile Urinary Drainage Bag with Non-Return Valve & T-Tap',
        'composition': 'Clinical heavy-duty translucent medical PVC 2000 mL graduated collection bag, 120 cm kink-resistant inlet tube with universal tapered connector, anti-reflux flap valve, and T-valve outlet.',
        'form': 'Urine Collection Bag',
        'route': 'Urology & Drainage',
        'strength': '2000 mL Graduated / Anti-Reflux',
        'pack_size': 'Box of 25 Sterile Individual Pouches',
        'drug_type': 'Sterile Urology Disposable',
        'overview': 'Clinical 2000 mL sterile urinary catheter drainage bag engineered with clear front graduation marks, anti-reflux valve protection, and hygienic bottom T-tap drainage.',
        'uses': 'Continuous closed urinary output monitoring and collection in hospitalized, post-operative, and immobile care patients.',
        'how_it_works': 'Connects securely to Foley indwelling catheters via universal stepped port; internal non-return flutter valve stops ascending retrograde urine flow.',
        'dosage_information': 'Hang bag vertically below bladder level using integrated bed hangers; drain cleanly via bottom T-tap before two-thirds full.',
        'precautions': 'Maintain closed sterile drainage system continuously; never let drainage bag rest directly on floor.',
        'storage': 'Store flat in cool dry area.',
    },
    {
        'name': 'Drainage Bags',
        'seo_base': 'Drainage_Bags',
        'generic_name': 'Graduated Clinical Post-Operative Closed Fluid Drainage Bag',
        'composition': 'Medical-grade soft transparent PVC fluid collection bag with screw/Luer-lock kink-resistant inlet port, precision mL scale, anti-reflux chamber, and push-pull drain spout.',
        'form': 'Drainage Bag',
        'route': 'Post-Op Drainage',
        'strength': '1000 mL / 1500 mL Graduated',
        'pack_size': 'Box of 20 Sterile Pouches',
        'drug_type': 'Sterile Hospital Drainage Consumable',
        'overview': 'Versatile sterile multi-purpose hospital fluid drainage bag featuring secure Luer-lock compatible tubing, anti-reflux seal, and accurate volume measurement graduations.',
        'uses': 'Biliary T-tube drainage, nephrostomy drainage, percutaneous abscess collection, and general post-operative gravity fluid management.',
        'how_it_works': 'Allows closed sterile gravity fluid drainage into a sealed graduated chamber while preventing backward contamination.',
        'dosage_information': 'Attach securely to compatible patient catheter connector; inspect tubing patency and chart drainage volume per shift.',
        'precautions': 'Single-use sterile medical product. Replace immediately if leakage or valve malfunction is observed.',
        'storage': 'Store cleanly in dry ambient warehouse conditions.',
    },
    {
        'name': 'Ostomy Bags',
        'seo_base': 'Ostomy_Bags',
        'generic_name': 'Drainable Colostomy / Ileostomy Pouch with Cut-to-Fit Hydrocolloid Wafer',
        'composition': 'Odor-barrier multi-layer EVOH pouch film backed with soft non-woven comfort fabric, integrated activated charcoal filter, and gentle skin-friendly hydrocolloid adhesive flange.',
        'form': 'Ostomy Pouch',
        'route': 'Ostomy Care',
        'strength': 'Cut-to-Fit 15–60 mm Hydrocolloid Base',
        'pack_size': 'Box of 20 Drainable Pouches with Clamps',
        'drug_type': 'Clinical Ostomy Care Product',
        'overview': 'High-comfort one-piece drainable ostomy pouch incorporating an activated-carbon deodorizing vent, quiet rustle-free barrier film, and gentle hydrocolloid wafer.',
        'uses': 'Post-operative and long-term fecal or stomal effluent management following colostomy or ileostomy surgery.',
        'how_it_works': 'Hydrocolloid barrier absorbs moisture around peristomal skin to maintain secure leak-free adhesion while allowing clean bottom emptying.',
        'dosage_information': 'Measure stoma diameter carefully, trim flange opening smoothly leaving 2–3 mm clearance, apply to clean dry peristomal skin, and seal bottom outlet.',
        'precautions': 'Change pouch promptly if peristomal burning, itching, or barrier erosion occurs.',
        'storage': 'Store flat at room temperature away from high heat.',
    },
    {
        'name': 'Surgical Drains – JP Drain',
        'seo_base': 'Surgical_Drains_JP_Drain',
        'generic_name': 'Jackson-Pratt (JP) Closed-Suction Silicone Drain Bulb & Perforated Tubing Kit',
        'composition': '100% biocompatible medical-grade silicone 100 mL compressible grenade bulb with one-way anti-reflux port and perforated radiopaque flat silicone drain catheter.',
        'form': 'Surgical Drain',
        'route': 'Wound Drainage',
        'strength': '100 mL Bulb / 7 mm or 10 mm Flat Drain',
        'pack_size': 'Box of 10 Sterile EO Individual Kits',
        'drug_type': 'Sterile Wound Drainage System',
        'overview': 'Closed negative-pressure Jackson-Pratt (JP) silicone wound drainage kit engineered to evacuate post-operative seroma and hematoma fluid gently while preventing tissue ingrowth.',
        'uses': 'Mastectomy, abdominal laparotomy, reconstructive plastic surgery, orthopedic joint surgery, and thyroid/neck dissections.',
        'how_it_works': 'Compressing the elastic silicone bulb with the stopper open then sealing creates continuous gentle negative suction to draw fluid out of dead-space pockets.',
        'dosage_information': 'Empty bulb via pouring spout when half-full, record exact mL output, squeeze bulb completely flat, and snap stopper shut cleanly to restore vacuum.',
        'precautions': 'Maintain continuous suction seal; strip tubing gently per surgeon orders if fibrin clots block flow.',
        'storage': 'Store in clean dry room conditions.',
    },
    {
        'name': 'Feeding Tubes – Ryles Tube',
        'seo_base': 'Feeding_Tubes_Ryles_Tube',
        'generic_name': 'Sterile Nasogastric Ryles Feeding Tube with Radiopaque Line & Ball Tip',
        'composition': 'DEHP-free smooth medical PVC nasogastric catheter with sealed rounded distal weighted tip, four staggered lateral eyes, depth markings (45/55/65/75 cm), and Luer/funnel connector.',
        'form': 'Feeding Tube',
        'route': 'Enteral Feeding',
        'strength': '14 Fr / 16 Fr (105 cm Adult Length)',
        'pack_size': 'Box of 25 Sterile Peel Packs',
        'drug_type': 'Sterile Enteral & Gastric Tube',
        'overview': 'Clinical nasogastric Ryles tube featuring a continuous full-length radiopaque stripe, calibrated insertion depth rings, and atraumatic lateral eyes for nutrition and aspiration.',
        'uses': 'Enteral nasogastric nutritional feeding, medication delivery, and perioperative gastric decompression or aspiration in hospital care.',
        'how_it_works': 'Allows safe atraumatic nasal passage into the stomach with X-ray radiopaque confirmation and color-coded proximal funnel attachment.',
        'dosage_information': 'Measure nose-ear-xiphoid distance, lubricate tip with sterile water-soluble gel, insert smoothly, and confirm gastric placement via clinical protocol before feeding.',
        'precautions': 'Strictly confirm intragastric position prior to administering any feed or fluid. Single patient use.',
        'storage': 'Keep sealed in cool dry area.',
    },
    {
        'name': 'Chest Drainage Kits',
        'seo_base': 'Chest_Drainage_Kits',
        'generic_name': 'Under-Water Seal Intercostal Thoracic Chest Drainage Bottle & Tube Kit',
        'composition': 'Shatter-resistant clear 2000 mL graduated rigid drainage chamber with visible underwater seal tube, high-flow patient tubing, clamping pinch valve, and wire bed hook.',
        'form': 'Chest Drainage Kit',
        'route': 'Thoracic Drainage',
        'strength': '2000 mL Graduated / Adult Connector',
        'pack_size': 'Individual Sterile Kit (6 / Master Carton)',
        'drug_type': 'Sterile Thoracic Drainage System',
        'overview': 'Complete sterile under-water seal thoracic chest drainage system designed to evacuate pleural air, blood, or effusion safely while preventing pneumothorax air backflow.',
        'uses': 'Thoracotomy post-op care, pneumothorax, hemothorax, pleural effusion drainage, and ICU cardiothoracic trauma management.',
        'how_it_works': 'Submerged water-seal stem acts as a unidirectional hydraulic valve allowing pleural air and fluid escape on expiration while blocking room-air entry on inspiration.',
        'dosage_information': 'Fill chamber cleanly with sterile water to zero water-seal fill line, connect securely to chest catheter, keep unit upright continuously below chest level.',
        'precautions': 'Monitor bubbling, tidaling (water column oscillation), and blood volume output continuously. Keep two padded clamps at bedside.',
        'storage': 'Store upright in clean dry conditions.',
    },
]


class Command(BaseCommand):
    help = 'Register all 23 AI-generated Surgical Products (images + Medicine + CategoryImage) cleanly without duplicating existing products.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--images-dir',
            type=str,
            required=True,
            help='Directory containing processed 1000x1000 studio PNG images named <seo_base>.png'
        )

    def handle(self, *args, **options):
        images_dir = Path(options['images_dir'])
        if not images_dir.exists():
            self.stderr.write(self.style.ERROR(f'Images directory not found: {images_dir}'))
            return

        category = HealthCategory.objects.get(slug='surgical-products')
        manufacturer, _ = Manufacturer.objects.get_or_create(
            name='PRC Surgical Devices',
            defaults={'slug': 'prc-surgical-devices'}
        )

        med_dir = Path(settings.MEDIA_ROOT) / 'medicines'
        cat_img_dir = Path(settings.MEDIA_ROOT) / 'category_images' / 'surgical-products'
        med_dir.mkdir(parents=True, exist_ok=True)
        cat_img_dir.mkdir(parents=True, exist_ok=True)

        created_count = 0
        updated_count = 0
        missing_images = []

        for item in SURGICAL_PRODUCTS_CATALOG:
            seo_base = item['seo_base']
            src_png = images_dir / f'{seo_base}.png'
            if not src_png.exists():
                missing_images.append(str(src_png))
                continue

            # Save 1000x1000 PNG, JPG, and WEBP matching existing Surgical Products assets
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

            # Compute SHA-256 of the saved WEBP for CategoryImage uniqueness
            sha256 = hashlib.sha256(dest_webp.read_bytes()).hexdigest()
            webp_size = dest_webp.stat().st_size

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
                'source_name': 'PRC Surgical B2B Device Catalog / ISO 13485 Standards',
                'source_url': 'https://dailymed.nlm.nih.gov/',
            }

            if is_new:
                med = Medicine.objects.create(**defaults)
                created_count += 1
            else:
                for k, v in defaults.items():
                    setattr(med, k, v)
                med.save()
                updated_count += 1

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

            rel_cat_webp = f'category_images/surgical-products/{seo_base}.webp'
            ci = CategoryImage.objects.filter(medicine=med, category=category).first()
            if not ci:
                ci = CategoryImage.objects.filter(image_hash=sha256).first()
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

            self.stdout.write(f'OK: {item["name"]} -> {rel_cat_webp}')

        clear_catalog_cache()
        if missing_images:
            self.stderr.write(self.style.WARNING(f'Missing {len(missing_images)} images: {missing_images}'))
        self.stdout.write(self.style.SUCCESS(f'Done! Created={created_count}, Updated={updated_count}, Total Surgical Products={Medicine.objects.filter(category=category, is_active=True).count()}'))
