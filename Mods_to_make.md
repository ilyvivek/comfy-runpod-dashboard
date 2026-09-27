Now: 

Why did the AI say that it discarded the most predictable? I thought we changed it so that it selects only based on "most unique, creative, etc..." That also applies to the original discard, not just selecting bewteen the last two survivors. 

Also, check the lastest AI agent conversation to see why is did not select the gold standard model. Is it because of the settings? If so, how can we fix this? 

Also, why did it create another plan and start generating another image when I only asked a questions and expected only an answer? 

I want to add a check box item to the queue panel that says "Automatically terminate pod once queue is drained". The default should be on so that it auto-terminates, like it does now. Toggling off will leave the pod running after the queue is done. 

I want to explore character creation. On civitai, I see some characters, which I think means every image with that character will have the same person with the same build and everything. How does this work? How can I create a character? I want to create a feature that will allow me to use the AI agent to create a character and refine it over time with experiments so that I can use that character to consistently generate images with the same person and same physique. The issue I am having right now is that I have been trying for a while to use the experiment feature to get the generator to create images with a consistent physique, but it hasn't been working. Would this solution work?

To verify: 

Perform a look through of all the GPU reliability and tracking functionality to make sure everything is working as intended. Each time you check this, bring it to my attention, but do not delete it, even if I ask to automatically delete items in this section. Only the user can delete this manually. This is to ensure we keep an eye on the GPU tracking functionality for a while to ensure it works properly long term. 

Perform a look through of the stall-history / never-again URL logic and the AI model-selection instructions to make sure everything is working as intended. Specifically: (a) a URL must only be branded never-again when it is VERIFIED dead (HTTP 404/410) or it stalled on 2 CONSECUTIVE uses on 2 DIFFERENT trusted GPU+cloud pairs (>=5 successful boots AND success:failure ratio >=2) — a single slow download must NEVER brand a URL dead; (b) a successful download between two stalls must break the chain, and two stalls on the SAME pair must never count; (c) the AI must not dodge the companion fetch by choosing a self-contained checkpoint, must ground its numeric settings (model knowledge note or settings_library), and must treat a model's OWN recorded evidence (purpose, comparisons, a user-verified gold-standard note) as valid justification. Each time you check this, bring it to my attention, but do not delete it, even if I ask to automatically delete items in this section. Only the user can delete this manually. This is to ensure we keep an eye on the stall-history and model-selection functionality for a while to ensure it works properly long term.

Perform a look through of the stall-history data file (dist/stall_history.json) to make sure it stays clean and only ever lists genuinely never-again URLs. Specifically: (a) a URL must only appear for a model when it was VERIFIED dead (HTTP 404/410) or it stalled on 2 CONSECUTIVE uses on 2 DIFFERENT trusted GPU+cloud pairs — a URL that merely downloaded slowly once must NEVER appear; (b) the file must not accumulate false positives caused by slow nodes (a slow download is a GPU/node problem, not a URL problem); (c) if a healthy URL does appear, investigate why it was recorded and fix the cause rather than just deleting the entry. Each time you check this, bring it to my attention, but do not delete it, even if I ask to automatically delete items in this section. Only the user can delete this manually. This is to ensure we keep an eye on the stall-history data file for a while to ensure it stays accurate long term.

In the actual generation sequence, I noticed there is a delay after "ComfyUI is online" appears and before "Submitting workflow..." appears. There is also a delay in starting the generation for the next queue job after the previous image was generated and downloaded. How can we remove these delays? Are there any other delays that can be fixed to improve generation time? 

Now, I realize we have the app look for the model info from Civitai, but currently, this only works for Civitai links. Is there a way to also just perform a search for non-Civitai links using the model name to get the info from Civitai? This should be a fallback for models that the app cannot get the info for using the link. Let's explore this more. 

Later: 

Let's figure out how to automatically upload generated images to Civitai Red. I tried uploading one of the images manually, but it did not detect the resources used in that image, so let's figure out how to do that. We need to preserve all the metadata that the app currently writes so that the app can properly use and process the image files in the app, but it should also be formatted such that Civitai can detect all the resources used so that other people can see them. Also, Civitai Red does not have a direct API, so we need to figure out how the app will even navigate and upload to Civitai Red to even perform the upload. 

Let's add a feature to explore the recipe database where it will just show me the list of models, loras, etc. that are stored and all the information that exists about them in the recipe database. 

Add to the pod startup (time threshold) failure message the option to restart the same generation with a new pod. 

Add metrics to measure GPU performance after ComfyUI is ready, including time for generation, time to workflow accepted, failure threshold?

Store AI conversations, create a convo history. 

Let's explore parallel generations on one pod. 

Explore character creation

Include model thoughts for previous messages as a fetch option if debugging is needed. 