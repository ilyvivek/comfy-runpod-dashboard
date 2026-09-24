Now: 

I want to refine the Experiment feature. How can we make it better and more effective? One thing I am thinking is to make some sort of comparison tests so that the AI can change one variable to understand how it affects the image and what the user things about that variable change. With this comparison test, it should develop a baseline and experiment image and then the app should know somehow to display both of those images side by side as a part of that experiment. The AI needs to communicate with the app to do this. What do you think? How can we make this even better? Enhancements? Blind spots? Quality of life upgrades? 

I have reason to believe that the search with AI tool in the stall popup (and possible elsewhere too) is not working properly. There was a model that stalled recently (realism by stable yogi) and I clicked the search with AI buttton, but it returned nothing. But, I then I searched manually on Civarchive.com and found at least two other mirrors with different URLs. Why didn't it present those other URLs too from all the sites at the same time? The AI search in the stall popup always needs to search each location, not just the first Civitai Red page, and then present all the URLs from all search locations. 

Now when I have multiple images in queue and the first one generates and the feedback window appears and I am typing out the feedback while the second image is being generated, it resets my feedback and displays the second image in the viewer once the second image generates, which is really annoying. Instead, if there is another image viewer open, any other image generations should not be displayed immediately. It should just silently be added to the gallery for the user to open after they are done with the first image. 

Let's fix the "Native clipboard copy returned false" error so that any text that is copied from the app copies to the native clipboard like any other text in any other app. 

Let's fix the app's OpenRouter API key so that it uses the correct one. First of all, where does it read the API key from? Is it not the env file in the dist folder? I have tried updating that API key, but it does not show any usage in OpenRouter account. 

To verify: 

I have been having issues with the tarball attempt for downloading ComfyUI. What is happening? But, when it does not do the tarball attempt, it works beautifully and downloads ComfyUI quickly. How can we get the pod set up, ComfyUI, model downloads to set up quicky and consistently?

Also, I want to emphasize that the model selection and prompt generation for images MUST be independent and separate from each other. I have seen the AI agent looking at the existing models and prompt in a running pod and simply reusing that. It should NOT do that. Instead, it should develop a completely new prompt and select models for that prompt, regardless of whether it is in the pod or not. 

Check the last few runs. I tried getting the AI agent to create a few images at a time. I was expecting it to design a few images independently, select the appropriate models and loras for each image independently, add to the pod, start the pod, and add each image to the queue so that the pod can run through each one at a time. Why did it fail? 

Also, when I asked for another image while one was being generated, it created a very similar prompt, reused the same models and loras, and queued the image. It needs to generate images that are unique without repetition. But, it was able to run through the queue continuously and generate all the image that were queued. We just need to get it to create new images that are unique and developed independently. 

Also, in these AI searches, it is executing all the searches, meaning Civitai red, civarchive, huggingface, etc.? For the last run, it only returned 1 URL for the two models that stalled and both times that URL was the one that stalled. This makes me think that it did not search everywhere for all existing URLs for that model. Also, when the URLs are presented, it should indicate the source so that the user can see which phase of the search produced that result. 

I want to add a button to the image viewer for each image that says "Ask AI". The intention of this feature is to send the details of that image to the AI (kinda like how it does for the feedback window) so that the user can ask questions about it, like model selection, etc. This button brings up a separate panel similar to the feedback panel that has a textbox for the user's question and a checkbox that says "Include image in request". It should be toggled off by default, but toggling on will also send the image in the request to the AI for it to look at directly. 

Now when I create an image with the AI agent while the pod is already running with models loaded, the agent is simply reusing those models. I don't want that. I want each image to be designed independently with no consideration of the previous models in the pod. If that means more models need to be loaded and use different models are used, that is fine. I just want each image to be designed and models/loras to be selected to optimize the selection for that specific image, not for previous images. It should also not simply repeat the same prompt and send the same prompt/image to the queue a second time. It needs to generate a new image from scratch each time. 

Later: 

The homepage is very cluttered with info that I don't actually need. Let's brainstorm how to clean it up without removing access to those elements. 

Let's figure out how to automatically upload generated images to Civitai Red. I tried uploading one of the images manually, but it did not detect the resources used in that image, so let's figure out how to do that. We need to preserve all the metadata that the app currently writes so that the app can properly use and process the image files in the app, but it should also be formatted such that Civitai can detect all the resources used so that other people can see them. Also, Civitai Red does not have a direct API, so we need to figure out how the app will even navigate and upload to Civitai Red to even perform the upload. 