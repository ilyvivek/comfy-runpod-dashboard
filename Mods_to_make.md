Now: 

Now, the stray pods panel is kinda hidden away in settings. Instead, whenever there are stray pods, I want the panel to appear on the homescreen. It should be in the bottom right of the homescreen and it should only appear when there are stray pods.  Then, remove that panel from settings. 

Move the GPU settings in the generation status card from under "Pod is running" to the top right of the card above the time/cost. 

Sometimes, I have noticed that the download progress in the generation status card is not updating properly. When the pod is downloading models AND I can see it in the logs, sometimes it does not update the progress bar. Why does that happen? Clearly the app is getting the download info because it is in the logs. 

I want to add a way to quickly and easily see the image design that the AI created. Let's add some fields to the plan card that displays the prompt, negative prompt, and all the models. Is there anything else we should include here to give the user an idea of what the image generation includes? Also, it is important to note here that these fields should be populated with the info the AI agent already provides. The agent shuold NOT be instructed to output separate info just for these fields, because that is redundant. The agent already outputs the list of models, the prompt, and negative, so this change simply displays it to the user. 

Whenever the AI agent is creating a character or body type, it must always include as many loras as possible so that it can start creating consistent results to refine. The refinement process can only be effective when the images being generated are consistent. 

Add 1 to success/failure ratio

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

Include model thoughts for previous messages as a fetch option if debugging is needed. 

Add pod metrics to queue panel. 