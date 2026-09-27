Now: 

There is a slight glow around the green lights in the generation status card in the AI panel, but no glow around the yellow and red lights. Add a glow to match. 

Remove the empty space in the left column. 

Adjust the width of the plan and generation status cards in the AI panel to match the width of the AI's output messages. Note that this means that there will not be enough horizontal space to account for the model downloading details under the progress bar. Instead, separate them into two lines: first should have the model being downloaded, second should have the GB and speed. 

Also, when the models start downloading, the app add some padding and empty space between the downloading models text and the progress bar (probably to add the X of Y models text). It should not add this space. The progress bar should not be pushed down because of this. 

I also want you to move the "Logs" button to the top right corner of the generation status card below the time and cost, remove the emoji and border. Change it to "Open Logs" and make the button smaller and have the font size and color match that of the cost/time. 

Let's also remove the four metrics in the top bar. 

I want to add some way to indicate in the generation status card itself which GPU was selected along with its VRAM size and cost. Thoughts on this? Where is the best spot in the card to include this info? 

Check the latest generation attempts. There was one where the AI did not format the plan properly or something. I don't want you to fix that, but I do want you to fix how the error message rendered, which I attached a screenshot of. The actual error message was not properly visible. 

Also, check the error in the last generations. What does it mean? How to fix? Also, why did it propose guideline edits when it was trying to set the negative prompt? How to fix with AI instruction fixes only? 

In the AI menu, when I hover on a button, it shows a message over the button with a description of that button. Remove that message. Hovering on a button should not show any message. 

In the actual generation sequence, I noticed there is a delay after "ComfyUI is online" appears and before "Submitting workflow..." appears. There is also a delay in starting the generation for the next queue job after the previous image was generated and downloaded. How can we remove these delays? Are there any other delays that can be fixed to improve generation time? 

I want to remove the queue button from the left column and move the queue menu/panel to the main homescreen to the right side of the AI panel. It should show ONLY when there are jobs queued and hide when the queue is empty. 

I also want to change how the AI is instructed to select the concept for the image. Instead of the strongest untold story, change it to "the most unique, creative, interesting story that tells the most enticing narrative". This applies to all 6 concepts, not just the final 2. 

To verify: 

Perform a look through of all the GPU reliability and tracking functionality to make sure everything is working as intended. Each time you check this, bring it to my attention, but do not delete it, even if I ask to automatically delete items in this section. Only the user can delete this manually. This is to ensure we keep an eye on the GPU tracking functionality for a while to ensure it works properly long term. 

Perform a look through of the stall-history / never-again URL logic and the AI model-selection instructions to make sure everything is working as intended. Specifically: (a) a URL must only be branded never-again when it is VERIFIED dead (HTTP 404/410) or it stalled on 2 CONSECUTIVE uses on 2 DIFFERENT trusted GPU+cloud pairs (>=5 successful boots AND success:failure ratio >=2) — a single slow download must NEVER brand a URL dead; (b) a successful download between two stalls must break the chain, and two stalls on the SAME pair must never count; (c) the AI must not dodge the companion fetch by choosing a self-contained checkpoint, must ground its numeric settings (model knowledge note or settings_library), and must treat a model's OWN recorded evidence (purpose, comparisons, a user-verified gold-standard note) as valid justification. Each time you check this, bring it to my attention, but do not delete it, even if I ask to automatically delete items in this section. Only the user can delete this manually. This is to ensure we keep an eye on the stall-history and model-selection functionality for a while to ensure it works properly long term.

Perform a look through of the stall-history data file (dist/stall_history.json) to make sure it stays clean and only ever lists genuinely never-again URLs. Specifically: (a) a URL must only appear for a model when it was VERIFIED dead (HTTP 404/410) or it stalled on 2 CONSECUTIVE uses on 2 DIFFERENT trusted GPU+cloud pairs — a URL that merely downloaded slowly once must NEVER appear; (b) the file must not accumulate false positives caused by slow nodes (a slow download is a GPU/node problem, not a URL problem); (c) if a healthy URL does appear, investigate why it was recorded and fix the cause rather than just deleting the entry. Each time you check this, bring it to my attention, but do not delete it, even if I ask to automatically delete items in this section. Only the user can delete this manually. This is to ensure we keep an eye on the stall-history data file for a while to ensure it stays accurate long term.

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