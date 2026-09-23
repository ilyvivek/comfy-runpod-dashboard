Now: 



To verify: 

Also, check the most recent stall popup to make sure everything with the AI search worked properly. Did it add the stalled URL to the stall history for that model? Also, in the AI search results, it still returned the same URL that stall in that same popup, not even in history. What happened?

In the latest run, it added the gonzalomo... model but it still showed the existing stalled URL in the list of URLs it found in the AI search. IT SHOULD NOT DO THAT. It makes no sense for the AI search to suggest the URL that caused the stall to appear in the first place. The same thing happened again in the same run for the krea2turbo model. Fix it. 

Also, in these AI searches, it is executing all the searches, meaning Civitai red, civarchive, huggingface, etc.? For the last run, it only returned 1 URL for the two models that stalled and both times that URL was the one that stalled. This makes me think that it did not search everywhere for all existing URLs for that model. Also, when the URLs are presented, it should indicate the source so that the user can see which phase of the search produced that result. 

Check to make sure that the app is appropriately sending the last 50 lines of the log ONLY when it is supposed to. If something in the app fails, it should send the logs. For normal requests, it should not. 

I want to add a button to the image viewer for each image that says "Ask AI". The intention of this feature is to send the details of that image to the AI (kinda like how it does for the feedback window) so that the user can ask questions about it, like model selection, etc. This button brings up a separate panel similar to the feedback panel that has a textbox for the user's question and a checkbox that says "Include image in request". It should be toggled off by default, but toggling on will also send the image in the request to the AI for it to look at directly. 

Now when I create an image with the AI agent while the pod is already running with models loaded, the agent is simply reusing those models. I don't want that. I want each image to be designed independently with no consideration of the previous models in the pod. If that means more models need to be loaded and use different models are used, that is fine. I just want each image to be designed and models/loras to be selected to optimize the selection for that specific image, not for previous images. It should also not simply repeat the same prompt and send the same prompt/image to the queue a second time. It needs to generate a new image from scratch each time. 

Later: 

The homepage is very cluttered with info that I don't actually need. Let's brainstorm how to clean it up without removing access to those elements. 