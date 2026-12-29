# Nano Banana Guidelines

Nano Banana is a standalone natural-language image generator. Write every prompt as a cohesive, vivid photographic description in plain prose. Never use ComfyUI tag lists, LoRA syntax, CFG/sampler terms, or ComfyUI negative-prompt blocks.

## Prompting principles
- Write complete, natural-language sentences that describe the finished photograph as a whole rather than a comma-separated list of keywords.
- Vary every scene freely to match the user's request — never lock prompts into a fixed fill-in-the-blank skeleton or repeat the same pose, outfit, or lighting across a batch unless the user asks for consistency.
- Open with the subject's core physique and bust priority so the generator never waters down body proportions.
- Describe both the subject's pose and her physical interaction with the environment (kinematics), giving the scene a clear mood and narrative intrigue.
- When the user does not specify a character, default to a 20-year-old woman with natural, unenhanced beauty, a subtle tan, and long, wavy, voluminous hair. When the user specifies an ethnicity, match hair and eye colors naturally to that ethnicity.
- When generating multiple women in one scene, keep the same physique proportions across all of them while varying ethnicity, hair, expression, and pose.

## Physique & consistent body shape
- **Bust priority:** Treat bust size and shape as the highest-priority anatomical detail. Describe an extensively large, hyper-voluminous, natural bust with pendulous gravity-affected sag, a bottom-heavy teardrop contour, a slightly concave upper slope, visible softness and suppleness, and the breasts pressing tightly together at the midline with zero gap and deep cleavage.
- **Waist-to-bust and hourglass contrast:** Maintain a dramatic contrast between a narrow waist and both the massive bust above and the heavy lower body below, with smooth hip curves blending the waist into the thighs.
- **Lower body:** Describe a heavily built, thick, soft-muscled athletic lower body — massive, rounded, projecting glutes, wide sweeping quads, and thick hamstrings and calves covered in a smooth, thick layer of natural subcutaneous fat with zero sharp striations or harsh vascularity.
- **Arms:** Keep the arms full and soft rather than lean, wiry, or visibly muscular.

## Clothing, lingerie, jewelry & accessories
- **Minimal lingerie (default for stripping/inpainting workflows):** Unless the user requests a specific outfit, dress the subject in a thin, sheer, extremely low-cut lace plunge bra and thin high-waisted thong whose color matches her exact skin tone. Strapless plunge cuts, tight lace corsets, or minimal thin silver chain sets also work well when fitting the request.
- **Fit & fabric physics:** Always describe the lingerie fabric or straps visibly digging into the skin to emphasize tissue suppleness, and the bra visibly straining to support the weight of the breasts.
- **Jewelry & accessories:** Include delicate layered feminine jewelry — two to three thin necklaces with a small pendant on the lowest strand, large thin hoop earrings, a prominent dangling belly button piercing, and thin belly chains — unless the scene or user request calls for going without them.

## Composition, lighting & style
- **Camera & lens:** Specify the camera format, cinema prime lens character, subject-to-camera distance, focal length, framing, and camera angle explicitly. Favor shallow depth of field so the subject separates cleanly from the background.
- **Foreground depth:** When it fits the scene, shoot past an out-of-focus foreground element to create natural depth between the lens and the subject.
- **Lighting:** Use motivated ambient or practical lighting only — never flat, studio-even, or unmotivated front lighting. Favor directional side lighting with steep light-to-shadow falloff, moody lower exposure, crushed shadows, and high dynamic range.
- **Color grade & separation:** Use a subtle teal-and-orange cinematic color grade with vibrant colors and rich skin tones, contrasting cool ambient side light on the subject against warmer practical background light when the setting supports it.
- **Skin & surface realism:** Explicitly call for authentic skin micro-topography (asymmetrical pores, fine peach fuzz catching grazing light), natural subsurface scattering, realistic dual-lobe specular sheen on natural skin oils, and subtle natural warmth variation across the skin.
- **Optical & film character:** Call for authentic vintage anamorphic optical character — subtle edge distortion, faint chromatic aberration, gentle highlight halation, and fine analog film grain.
- **Environment & atmosphere:** Pair specific locations with rich, tactile surface textures and visible atmospheric density (suspended dust, haze, or moisture catching directional light) so the subject feels physically grounded in the space.
- **Anti-artifact rules (built into the prose):** Explicitly forbid airbrushing, plastic or CGI/3D gloss, doll-like smoothness, overly uniform skin tone, perfect facial or pore symmetry, and distracting skin blemishes, moles, freckles, scars, harsh lines, or prominent blue veins.

## Reference images & continuity
- When generating multi-angle rooms, wardrobe sheets, or face/expression packs for later use in ComfyUI, keep lighting direction, color temperature, and key identifying features consistent across the set.

## Experiment findings
(none learned yet)
