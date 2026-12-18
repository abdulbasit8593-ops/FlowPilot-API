# -*- coding: utf-8 -*-
"""Example kit for the flow-animation-skill: a complete, valid, runnable kit (free models only).

Copy this file into your kit folder (flow_kit(action='new') does that) and replace the data
top to bottom. The server reads it with flow_kit(action='validate'|'status'|...) and
flow_generate(kit=..., stage=...). Nothing here is rendered twice: write every prompt once,
the server adds the reference numbering, the style DNA and the no-text clause.

Placeholders inside start / end / video text:
  {MB}      first mention -> CAST["MB"]["long"] with {n} = the image number of MB in this clip's refs;
            later mentions -> the plain name. In video text always the plain name.
  {#MB}     just "Image n".
  {F_B03}   a continuity reference: "Image n" of the approved B03 frame (CONT maps F_B03 -> B03; the id is matched
            case-sensitively, so {F_E1a} needs the CONT key "F_E1a"). Start/end text only, never in video text.
Reference order = Image numbering = the order of the clip's refs list.
"""

SLUG = "example"
TITLE = "Example: the 3 p.m. slump"
BRAND = "Dawn Brew (fictional)"
PROJECT = None            # a Flow project id; flow_kit(action='new') creates one and stores it in state.json
FORMAT = {"aspect": "9:16", "seconds": 4, "safe_45": False}
# Models default to config (Nano Banana Pro for sheets and frames, Veo 3.1 - Lite [Lower Priority] for videos).
# Per clip: seconds=4|6|8, realistic=True (Gemini Omni 1.1 Flash x1, costs credits -> flow_generate(allow_paid=true)).

# ---------------------------------------------------------------- script
HOOK_LINES = {
    "H1": "If your afternoon crash hits before your coffee does, this is for you.",
    "H2": "I used to fall asleep in my own meetings. Then I changed one thing.",
}
HOOKS = [
    ("H1", [("K01", "If your afternoon crash hits before your coffee does,"), ("K02", "this is for you.")]),
    ("H2", [("K03", "I used to fall asleep in my own meetings."), ("K04", "Then I changed one thing.")]),
]
BODY = [
    "Every day at three my brain just switched off.",
    "Coffee gave me a spike and then a harder crash.",
    "A friend handed me Dawn Brew: lion's mane, cordyceps and a quarter of the caffeine.",
    "The lift is slow and steady, so there is no crash at four.",
    "Two weeks in, I was finishing my work before the meetings even started.",
    "Try it for thirty days, and if your afternoons don't change, you get your money back.",
]

# ---------------------------------------------------------------- style blocks (appended by the server)
DNA = {
    "PIXAR": ("Style: a stylized 3D animated film still from a premium Pixar/Disney feature, clearly an animated cartoon and not "
              "photorealistic: simplified, rounded, appealing shapes, big expressive eyes with large irises, hair and stubble sculpted "
              "in soft simplified clumps, warm cinematic lighting with soft window light and practical lamps, gentle bloom, shallow "
              "depth of field, cozy detailed office and home interiors, rich warm color grade, clean noise-free render with smooth "
              "surfaces. Vertical 9:16. No captions, subtitles, watermarks or extra text."),
    "MICRO": ("Style: Pixar-quality 3D microscopic animation still: glossy stylized cells and molecules with clean readable shapes, "
              "soft inner glow, volumetric light and floating particles, shallow depth of field, warm color grade, clean noise-free "
              "render. Vertical 9:16. No labels, captions or text."),
    "PRODUCT": ("Style: photoreal premium product shot that matches a Pixar-style 3D ad: warm morning window light, soft shadows, "
                "shallow depth of field, crisp label detail, clean smooth surfaces. Vertical 9:16. No captions or extra text."),
    "SHEET": ("Style: the same stylized Pixar/Disney 3D character design as the project, clearly an animated cartoon, soft even "
              "studio lighting with a soft rim light, clean noise-free render. Landscape 16:9."),
    "WIDE": "Camera: wide shot, 24mm lens, eye level.",
    "MEDSHOT": "Camera: medium shot, 35mm lens.",
    "CLOSE": "Camera: close-up, 85mm lens, shallow depth of field.",
    "POV": "Camera: first-person point of view from his own eyes, slight wide angle.",
    "SAFE": ("Composition: this 9:16 frame will also be shown centre-cropped to 4:5, so only the middle two-thirds of its height "
             "counts; keep every head and every label inside that middle band."),
}
VDNA = {
    "CHAR": ("Keep the exact Pixar-style look, character designs, lighting and composition of the first frame. Natural, expressive "
             "character animation; gentle cinematic camera. His mouth stays closed. No captions or on-screen text, no extra characters, "
             "no face morphing. 9:16."),
    "MED": "Keep the exact look of the first frame. Smooth, soft, continuous Pixar-style medical animation; no labels, no text. 9:16.",
    "PROD": ("Keep the exact look of the first frame. The product stays steady with the label facing the camera; the label stays "
             "sharp and unchanged; nothing appears or disappears. No captions or on-screen text. 9:16."),
}

# ---------------------------------------------------------------- cast (reference keys used as {KEY})
CAST = {
    # name = how later mentions read; sheet = the sheet attached for this key; long = the first mention ({n} = its Image number)
    "LEO": dict(name="Leo", sheet="C1",
                long=("Leo from Image {n} (42-year-old man, medium build, short dark curly hair, round glasses, light-brown skin, "
                      "tired kind eyes, light-blue office shirt with rolled sleeves and a loosened navy tie)")),
    "MAYA": dict(name="Maya", sheet="C2",
                 long=("Maya from Image {n} (38-year-old woman, athletic build, black hair in a high bun, warm brown skin, bright "
                       "confident smile, mustard knit sweater and dark jeans)")),
    "JAR": dict(name="the Dawn Brew jar", sheet="S0",
                long="the Dawn Brew jar from Image {n} (label exactly as in the reference)"),
}

# Sheets: the product sheet first (id S0), then one sheet per character in the required layout.
# kind='product' sheets use their own prompt verbatim; character sheets are built from SHEET_HEAD + body + DNA['SHEET'].
# source: absolute path(s) of the user's product photo / supplied art to attach (optional). attach: other sheet ids to attach.
SHEET_HEAD = (
    "Character reference sheet, landscape 16:9, on a seamless dark charcoal studio background with a soft vignette and soft even "
    "studio lighting. Layout: a narrow left column about a quarter of the frame's width, and a full-body turnaround filling the rest. "
    "Left column, top: a large close-up of the character from the head to mid-chest, {pose}, with a {expr} expression, fading softly "
    "into the dark background at the bottom. Left column, below the close-up: the name '{name}' in large bold white uppercase letters "
    "with wide letter spacing, a thin light-grey divider line with a small star in its middle, then a character card in small clean "
    "uppercase sans-serif text, each label in bold followed by its value, long values wrapping with a hanging indent, exactly these "
    "lines: {card}. Right side: a full-body turnaround of the same character in four views side by side, evenly spaced, all at the "
    "same scale and standing on one baseline, in a relaxed neutral pose with arms at the sides and feet fully visible: front view, "
    "three-quarter view, back view, right side profile. Identical face, hair, outfit, proportions and colors in every view. No other "
    "text, labels, logos or watermarks."
)
SHEETS = [
    dict(id="S0", kind="product", name="Dawn Brew jar + scoop sheet", source=None,
         prompt=("A clean photoreal product reference sheet on a seamless light-grey studio background with soft even light: on the "
                 "left a short wide matte cream-coloured jar with a wooden screw lid in straight front view, on the right the same jar in "
                 "three-quarter view, and between them a small wooden scoop with a little heap of fine brown powder. The label is "
                 "sage green with 'DAWN BREW' in bold white serif letters, 'MUSHROOM COFFEE BLEND' in small white capitals below it and "
                 "a small line drawing of a sunrise over two mushrooms. No other text anywhere. Landscape 16:9, 2K.")),
    dict(id="C1", kind="character", name="Leo", card_name="LEO", pose="rubbing one eye under his glasses with a sheepish half smile",
         expr="tired but warm",
         card=[("Age", "42"), ("Occupation", "Project manager"), ("Hometown", "Leeds"), ("Personality", "Kind, dry humour, overworked"),
               ("Loves", "His kids, Sunday football"), ("Fears", "The 3 p.m. slump")],
         body=("Character, LEO: a 42-year-old man of medium build and average height; light-brown skin; short dark curly hair; round "
               "glasses; tired kind eyes and faint shadows under them; a short neat beard. Outfit: light-blue office shirt with rolled "
               "sleeves, a loosened navy tie, charcoal trousers, brown leather shoes.")),
    dict(id="C2", kind="character", name="Maya", card_name="MAYA", pose="holding up one finger as if making a point",
         expr="bright, confident", attach=["C1"],
         card=[("Age", "38"), ("Occupation", "Ops lead"), ("Hometown", "Leeds"), ("Personality", "Energetic, direct, generous"),
               ("Loves", "Morning runs, good coffee"), ("Fears", "Boring meetings")],
         body=("Image 1 is Leo's approved character sheet: match its exact art style, render quality, sheet layout and background. "
               "Character, MAYA: a 38-year-old woman, athletic build; warm brown skin; black hair in a high bun; a bright confident "
               "smile. Outfit: mustard knit sweater, dark jeans, white sneakers.")),
]

# Continuity: {F_B03} in a later clip attaches the approved B03 frame ("Image n is my approved B03 frame ...").
CONT = {"F_B03": "B03"}

# ---------------------------------------------------------------- clips (one shot each)
C = []


def clip(**k):
    C.append(k)


# Hook clips
clip(id="K01", vo="If your afternoon crash hits before your coffee does,", reg="Story", refs=["LEO"], dna=["MEDSHOT", "PIXAR"],
     start=("A bright open-plan office at mid-afternoon, soft daylight through tall windows. {LEO} sits at his desk with his chin "
            "propped on one hand, eyelids drooping, while a full mug of coffee steams untouched beside his keyboard; a wall clock "
            "behind him reads three."),
     video="Leo's eyelids droop and his head slips off his hand; he jolts upright, blinks hard and stares at the untouched coffee. Slow push-in.",
     sound="quiet office hum, a soft keyboard clatter", note="Hook 1 opener.")
clip(id="K02", vo="this is for you.", reg="Story", refs=["LEO"], dna=["CLOSE", "PIXAR"],
     start=("The same office: {LEO} looks straight into the lens with a knowing half smile and raises one hand to point at the viewer, "
            "the untouched coffee mug blurred in the foreground."),
     video="Leo points firmly at the camera with a knowing nod, then taps the rim of the mug twice. Gentle push-in.", sound="room tone, two soft taps")
clip(id="K03", vo="I used to fall asleep in my own meetings.", reg="Story", refs=["LEO", "MAYA"], dna=["WIDE", "PIXAR"],
     start=("A glass-walled meeting room: {LEO} sits at the head of the table fast asleep with his head tipped back, a presentation "
            "clicker still in his hand, while {MAYA} and two blurred colleagues stare at him; a slide reading nothing but a bar chart "
            "glows on the screen behind."),
     video="Leo snores softly; the clicker slips from his fingers and clatters on the table; Maya raises an eyebrow and folds her arms. Static camera.",
     sound="a soft snore, a plastic clicker hitting the table")
clip(id="K04", vo="Then I changed one thing.", reg="Product", refs=["LEO", "JAR"], dna=["CLOSE", "PIXAR"],
     start=("Close on {LEO}'s hands setting {JAR} down on his desk next to the old coffee mug, morning light; his face, smiling, is "
            "soft in the background."),
     video="He sets the jar down, slides the old mug away with one finger and gives the jar a small approving tap. The label stays sharp and unchanged.",
     sound="a soft thud, a mug sliding", vdna="PROD")

# Body clips
clip(id="B01", vo="Every day at three my brain just switched off.", reg="Story", refs=["LEO"], dna=["MEDSHOT", "PIXAR"],
     start=("The open-plan office at three o'clock: {LEO} stares blankly at a monitor full of a spreadsheet, mouth slightly open, the "
            "cursor blinking; the wall clock reads three and the light has gone flat and grey."),
     video="He stares, blinks slowly, and his gaze drifts off the screen to nowhere; the cursor keeps blinking. Very slow push-in.",
     sound="a faint monitor hum, a slow blink of silence")
clip(id="B02", vo="Coffee gave me a spike and then a harder crash.", reg="Micro", refs=[], dna=["MICRO"],
     start=("A stylized microscopic scene inside a warm golden bloodstream: a burst of jagged bright-orange caffeine sparks shoots "
            "upward like fireworks, then a cluster of dull grey dimming particles tumbles down behind it."),
     video="The orange sparks flare up fast, then fizzle and fall as grey dim particles while the glow around them fades. Static camera.",
     sound="a rising fizz, then a soft deflating sigh", vdna="MED")
clip(id="B03", vo="A friend handed me Dawn Brew: lion's mane, cordyceps and a quarter of the caffeine.", reg="Product",
     refs=["MAYA", "LEO", "JAR"], dna=["MEDSHOT", "PIXAR"],
     start=("The office kitchen in warm morning light: {MAYA} holds out {JAR} across the counter to {LEO}, who takes it with both hands "
            "and a curious look; a small dish of dried lion's mane and cordyceps mushrooms sits beside a half-empty coffee pot."),
     video="Maya passes the jar; Leo turns it to read the label and raises his eyebrows. The label stays sharp and unchanged. Gentle push-in.",
     sound="a jar set on a counter, a quiet kitchen")
clip(id="B04", vo="The lift is slow and steady, so there is no crash at four.", reg="Micro", refs=[], dna=["MICRO"],
     start=("The same stylized golden bloodstream: a smooth, even river of soft warm-gold particles flows forward steadily, no sparks, "
            "no falling grey particles, a calm glow filling the vessel."),
     video="The gold particles flow forward at one steady pace, the glow brightening very gently and holding. Slow drift forward.",
     sound="a calm low hum", vdna="MED")
clip(id="B05", vo="Two weeks in, I was finishing my work before the meetings even started.", reg="Story", refs=["LEO"],
     dna=["MEDSHOT", "PIXAR"],
     start=("The open-plan office, bright afternoon: {LEO} sits upright and alert, typing briskly, a nearly empty to-do list on a "
            "notepad beside the keyboard with every line ticked but one; the wall clock reads a quarter to three."),
     end=("The same frame a moment later: the last line of the to-do list is ticked, Leo leans back with his hands clasped behind his "
          "head and a satisfied grin, and the clock reads three."),
     video="Leo types the last line, ticks the final item with a pen, and leans back grinning with his hands behind his head. Static camera.",
     sound="brisk typing, a pen tick, a chair creak")
clip(id="B06", vo="Try it for thirty days,", reg="Product", refs=["JAR", "F_B03"], dna=["CLOSE", "PIXAR"],
     start=("Close on {JAR} standing on the office kitchen counter from my approved B03 frame, warm sunlight flaring softly across the "
            "label, a wooden scoop resting against it."),
     video="Slow push-in on the jar as warm sunlight drifts across the label and dust motes float through the light. The label stays sharp and unchanged.",
     sound="a soft warm room tone", vdna="PROD")
clip(id="B07", vo="and if your afternoons don't change, you get your money back.", reg="Story", refs=["LEO"], dna=["CLOSE", "PIXAR"],
     start=("The open-plan office: {LEO} looks straight into the lens with a relaxed, confident smile and gives a small reassuring "
            "shrug, palms up, the afternoon light warm on his face."),
     video="Leo shrugs with open palms, smiles wider and gives a single slow nod to the camera. Gentle push-in.",
     sound="room tone, a soft breath")
clip(id="B08", vo="(end card)", reg="Product", refs=["JAR"], dna=["PRODUCT"],
     start=("{JAR} centred on a clean sage-green studio background with soft morning light, a small wooden scoop with brown powder in "
            "front of it, generous empty space above and below for an end-card title."),
     video="Slow push-in on the jar as the light brightens very gently; nothing else moves. The label stays sharp and unchanged.",
     sound="a soft warm tone", vdna="PROD", note="End card: the editor adds the title and the guarantee as text.")

CLIPS = C

# Which body line each clip rebuilds (0-based BODY index). Slices must rebuild the line word for word.
BODY_MAP = [
    (0, ["B01"]),
    (1, ["B02"]),
    (2, ["B03"]),
    (3, ["B04"]),
    (4, ["B05"]),
    (5, ["B06", "B07"]),
]
SECTIONS = [
    ("The slump", "B01", "B02", "Where the problem lives: the desk at three, then the spike-and-crash inside the body."),
    ("The change", "B03", "B05", "The product arrives, the mechanism, the result two weeks later."),
    ("Offer", "B06", "B08", "Guarantee and the end card."),
]

# ---------------------------------------------------------------- teardown, accuracy, edit spec, compliance
TEARDOWN = {
    "stats": [("45 s", "runtime, 1080x1920"), ("24", "shots, about 1.9 s each"), ("1st person", "he tells his own story"), ("~2.7", "words per second")],
    "rules": [("One picture per clause", "Every clause gets its own literal picture."),
              ("Story, mechanism, product", "Three registers rotate; never more than three shots in one."),
              ("The payoff mirrors the hook", "The ad ends on the same desk, now awake.")],
    "beats": [("0:00", "If your afternoon crash...", "Man asleep at a desk, coffee untouched", "Story")],
}
IMPROVEMENTS = [
    ("Caffeine honestly", "The spike-and-crash is shown as particles, not as a medical claim."),
]
EDIT_SPEC = [
    ("Order of work", "Record the VO first; cut the picture to it. Each clip's VO slice is its caption."),
    ("Pace", "A new image every 1.5-2.5 s; split any clip longer than 3 s into a push-in and a closer reframe."),
    ("Transitions", "Hard cuts on words; a 2-frame white flash into B03 (the product)."),
    ("Captions", "3-4 words per card, bold white, centred around 60% height; never split 'Dawn Brew'."),
    ("Export", "1080x1920, 30 fps, H.264; plus a 1080x1350 centre crop when the feed needs 4:5."),
]
COMPLIANCE = [
    "'you get your money back' needs the real guarantee terms on the end card.",
    "No health claims beyond 'no crash': keep the mechanism visual, not medical.",
]
