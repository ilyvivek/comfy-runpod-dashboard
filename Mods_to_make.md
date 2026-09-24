Now: 

Take a look at the AI thinking. I have seen it mention "proven recipe shape" multiple times. What does this mean? Is there a specific spot in the AI instructions or assembled prompt where it is hinting to the AI that it should use a specific combination? It should not do this. I want the AI to only see the raw models and info and it should select the combination of models and loras that would best fit the designed image prompt. 

Also, I want to emphasize that the model selection and prompt generation for images MUST be independent and separate from each other. I have seen the AI agent looking at the existing models and prompt in a running pod and simply reusing that. It should NOT do that. Instead, it should develop a completely new prompt and select models for that prompt, regardless of whether it is in the pod or not. 

Check the last few runs. I tried getting the AI agent to create a few images at a time. I was expecting it to design a few images independently, select the appropriate models and loras for each image independently, add to the pod, start the pod, and add each image to the queue so that the pod can run through each one at a time. Why did it fail? 

Also, when I asked for another image while one was being generated, it created a very similar prompt, reused the same models and loras, and queued the image. It needs to generate images that are unique without repetition. But, it was able to run through the queue continuously and generate all the image that were queued. We just need to get it to create new images that are unique and developed independently. 

Let's think of other ideas and brainstorm ways to get the AI to create unique images without repetition. Should we have it just completely disregard the user's preferences for specific themes and stories? Just an idea, not a suggestion. Let's throw some ideas around. 

I have been having issues with the tarball attempt for downloading ComfyUI. What is happening? But, when it does not do the tarball attempt, it works beautifully and downloads ComfyUI quickly. How can we get the pod set up, ComfyUI, model downloads to set up quicky and consistently?

Add "Color grading" to criteria. 

Make the feedback textbox taller so it takes up the vertical empty space. 

To verify: 

Also, in these AI searches, it is executing all the searches, meaning Civitai red, civarchive, huggingface, etc.? For the last run, it only returned 1 URL for the two models that stalled and both times that URL was the one that stalled. This makes me think that it did not search everywhere for all existing URLs for that model. Also, when the URLs are presented, it should indicate the source so that the user can see which phase of the search produced that result. 

I want to add a button to the image viewer for each image that says "Ask AI". The intention of this feature is to send the details of that image to the AI (kinda like how it does for the feedback window) so that the user can ask questions about it, like model selection, etc. This button brings up a separate panel similar to the feedback panel that has a textbox for the user's question and a checkbox that says "Include image in request". It should be toggled off by default, but toggling on will also send the image in the request to the AI for it to look at directly. 

Now when I create an image with the AI agent while the pod is already running with models loaded, the agent is simply reusing those models. I don't want that. I want each image to be designed independently with no consideration of the previous models in the pod. If that means more models need to be loaded and use different models are used, that is fine. I just want each image to be designed and models/loras to be selected to optimize the selection for that specific image, not for previous images. It should also not simply repeat the same prompt and send the same prompt/image to the queue a second time. It needs to generate a new image from scratch each time. 

Later: 

The homepage is very cluttered with info that I don't actually need. Let's brainstorm how to clean it up without removing access to those elements. 

I want to refine the Experiment feature. How can we make it better and more effective? One thing I am thinking is to make comparison tests. 
