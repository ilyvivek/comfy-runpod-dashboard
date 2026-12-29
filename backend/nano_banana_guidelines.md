# Nano Banana Guidelines

Nano Banana is a standalone natural-language image generator. Build every prompt by combining the verbatim building blocks below (in this exact order) with your own free-form creative description of the subject, pose, setting, camera, and lighting. Never paraphrase or soften the verbatim blocks, never use ComfyUI tag lists, LoRA syntax, or CFG/sampler terms, and never add unrequested tattoos or ComfyUI headroom lines.

## Exact Prompt Order & Verbatim Building Blocks

Include these five blocks **verbatim** in order for standard character/lingerie images (skip or override a block ONLY when the user explicitly requests something different — such as a custom outfit, a room/background plate with no person, or a face-only portrait):

### 1. Opening Core Directive (always first)
`Core Directive: The bust shape and size is the most important aspect of the image. Ensure you give the bust a large size while maintaining a pendulous sag, natural teardrop shape and suppleness. Ensure that the breasts are pressing against each other at midline so that there is zero gap between the breasts.`

### 2. Photographic & Skin Micro-Topography Foundation
`A hyper-realistic, raw, unedited photograph captured on a medium format digital sensor. The image is defined by a shallow depth of field (f/1.8), creating profound optical separation and smooth bokeh. Color grade should be a subtle teal and orange color grade with vibrant colors, rich skin tones, and crushed shadows to create high dynamic range, sharp contrast, and steep lighting fall off. Also, ensure the overall image has a lower exposure for a more moody look. The skin texture must exhibit uncompromising biological authenticity while maintaining flawless, radiant aesthetic elegance. Render precise micro-topography, including beautifully asymmetrical pore distribution, invisible micro-comedones, and vellus hair catching grazing light. The lighting must interact with the tissue using accurate physical principles: implement rigorous subsurface scattering (SSS) to show epidermal translucency, and dual-lobe specularity to capture the accurate refraction of light against natural sebum and micro-perspiration. Introduce extremely faint, barely perceptible chromatic heterogeneity via faint subcutaneous vascularity (subtle capillary redness and faint venous undertones) to mimic warm, youthful vitality, strictly ensuring a pristine complexion devoid of harsh vascularity. Absolutely no frequency separation, high-pass filtering, CGI smoothing, or artificial airbrushing.`

### 3. Subject Identity (free-form)
- Describe the subject freely in natural prose: unless the user specifies a character or ethnicity, default to a strictly 20-year-old woman with natural, unenhanced supermodel beauty, a subtle tan, piercing eyes, and long, wavy, voluminous hair.
- When the user specifies an ethnicity, match hair and eye colors naturally to that ethnicity.
- When generating multiple women in one scene, explicitly state that all of them share the same physique and clothing attributes while varying ethnicity, hair, expression, and pose.

### 4. Physique Block (verbatim — never soften with words like "toned" or "curvy muscular")
`She possesses a hyper-realistic, structurally contrasting athletic build. Her lower appendages exhibit extreme thickness and heavy volume, featuring hypertrophied, massive muscle bellies enveloped in a visibly soft, thick layer of natural subcutaneous adipose tissue. Her upper legs are remarkably substantial, thick, and heavy with soft muscle fullness, completely lacking any sharp definition or vascularity, creating a supple appearance. Her arms should be large and fat, but not muscular or built. She should have a natural, athletic hourglass shape with smooth curves in her hips that blend her waist into her thighs. Her bust is extensively massive and hyper-voluminous in natural volume, positioned with no space between the breasts so that there is a deep cleavage line, while maintaining a perfect natural shape, anatomical contour, visible and obvious suppleness, and natural sag, affected naturally by gravity to give a bottom heavy shape. The upper slope of each breast is slightly concave for a natural, supple look and the breasts overall must be extremely gelatinous and appear jiggly. You MUST ensure that there is a large difference between her waist circumference and bust circumference. Her lower body exhibits the absolutely massive, overpowering architecture of intense muscular development combined with soft bodily thickness. She should have the full shape of a thick/phat, aesthetic 'gym girl' build, without excessive definition. The glutes, quads, hamstrings, and calves MUST all have an insane amount of soft muscular tissue. The glutes are fat, massive, powerful, and naturally rounded, with pronounced projection and volume. The quadriceps feature an immense, dramatic lateral sweep, while the hamstrings and calves are overwhelmingly thick, heavily muscled, and softened by a healthy, natural fat distribution that creates a dense, powerful shape without striations.`

### 5. Default Clothing & Jewelry Block (verbatim — use unless user asks for a different outfit)
`She is wearing a thin, sheer, lace lingerie bra and thong set. The color should exactly match the model's skin color and tone. The bra should be a see-through plunge bra. Also ensure that the bra is extremely low cut. The thong should be thin and high waisted. The clothing fabric should naturally dig into the model's skin to show the suppleness of her body tissue and the bra must be visibly and obviously straining and struggling to support the weight of the breasts. She is wearing 2-3 thin necklaces with the bottom one having a small, cute pendant. She is also wearing large, thin hoop earrings. She also has a prominent, dangling belly button piercing. She also has thin belly chains.`
- Never paraphrase this lingerie wording into explicit or provocative slang that trips Gemini's safety filter, and never ask for nudity in Nano Banana prompts.

### 6. Creative Scene, Kinematics, Camera & Atmosphere (100% free-form)
- Vary every scene freely to match the user's request — never repeat the same pose, setting, or mood across a batch unless the user asks for consistency.
- Describe the subject's body position, physical interaction with the setting (kinematics), and overall mood with narrative intrigue.
- Specify a premium cinema prime lens, subject-to-camera distance, focal length, framing, and camera angle.
- Describe a specific setting with rich surface textures, motivated ambient side lighting illuminating only one side of the subject, a dirty foreground (shooting past out-of-focus foreground elements for depth), atmospheric density catching directional light, and cool ambient side light contrasted against distant warm practical background light.
- Include vintage anamorphic optical character (subtle edge distortion, faint chromatic aberration, highlight halation, and fine 35mm film grain).

### 7. Closing Negative Prompts Line (verbatim, always last)
`Negative Prompts: airbrushed, plastic, CGI, smooth, doll-like, over-retouched, high-pass filter, frequency separation, flat lighting, uniform skin tone, perfect symmetry, 3D render, octane render, moles, prominent veins, blue veins, dark spots, blemishes, hyperpigmentation, dermatological anomalies, skin tags, freckles, scars, harsh lines.`

## Reference images & continuity
- When generating multi-angle rooms, wardrobe sheets, or face/expression packs for later use in ComfyUI, keep lighting direction, color temperature, and key identifying features consistent across the set.

## Experiment findings
(none learned yet)
