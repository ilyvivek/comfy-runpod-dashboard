Now: 

Now when I create an image with the AI agent while the pod is already running with models loaded, the agent is simply reusing those models. I don't want that. I want each image to be designed independently with no consideration of the previous models in the pod. If that means more models need to be loaded and use different models are used, that is fine. I just want each image to be designed and models/loras to be selected to optimize the selection for that specific image, not for previous images. It should also not simply repeat the same prompt and send the same prompt/image to the queue a second time. It needs to generate a new image from scratch each time. 

Check the run from around 3pm. Why did it fail and how can we prevent it from failing again like that? Also, did the AI agent do a good job of resolving the issue in real time? Why wasn't it able to trigger another image generation after fixing it? 

Also, check the most recent stall popup to make sure everything with the AI search worked properly. Did it add the stalled URL to the stall history for that model? Also, in the AI search results, it still returned the same URL that stall in that same popup, not even in history. What happened?

To verify: 

I want to add a button to the image viewer for each image that says "Ask AI". The intention of this feature is to send the details of that image to the AI (kinda like how it does for the feedback window) so that the user can ask questions about it, like model selection, etc. This button brings up a separate panel similar to the feedback panel that has a textbox for the user's question and a checkbox that says "Include image in request". It should be toggled off by default, but toggling on will also send the image in the request to the AI for it to look at directly. 

I want to add to the AI instructions that in the output for an image creation, it must always provide its rationale for why it selected each and every model. The reason for this is because I find that the AI is always selecting the same models and loras without much variety, even though I have a ton of models and loras in the recipe database. This rationale will give us info so we can adjust the AI isntructions in the future based on how the agent is selecting the models and loras. 

Whenever the stall sequence uses the AI search (or manual input) to replace the URL for a stalled model, it must keep a record of previous URLs used that also stalled so that those URLs are not used again in the future. If the new URL stalls again, the next AI search should not get any of the URLs from the stall history for that model. This guarantees that the URLs that are tried when a model stalls are always new and never a URL that we know does not work. 

Later: 

The homepage is very cluttered with info that I don't actually need. Let's brainstorm how to clean it up without removing access to those elements. 