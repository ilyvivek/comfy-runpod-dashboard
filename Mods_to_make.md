Now: 



To verify: 

I have reason to believe that the search with AI tool in the stall popup (and possible elsewhere too) is not working properly. There was a model that stalled recently (realism by stable yogi) and I clicked the search with AI buttton, but it returned nothing. But, I then I searched manually on Civarchive.com and found at least two other mirrors with different URLs. Why didn't it present those other URLs too from all the sites at the same time? The AI search in the stall popup always needs to search each location, not just the first Civitai Red page, and then present all the URLs from all search locations. 

Now when I have multiple images in queue and the first one generates and the feedback window appears and I am typing out the feedback while the second image is being generated, it resets my feedback and displays the second image in the viewer once the second image generates, which is really annoying. Instead, if there is another image viewer open, any other image generations should not be displayed immediately. It should just silently be added to the gallery for the user to open after they are done with the first image. 

Let's fix the "Native clipboard copy returned false" error so that any text that is copied from the app copies to the native clipboard like any other text in any other app. 

Let's fix the app's OpenRouter API key so that it uses the correct one. First of all, where does it read the API key from? Is it not the env file in the dist folder? I have tried updating that API key, but it does not show any usage in OpenRouter account. 

I am not able to see the feedback I gave for an image when I reopen its feedback window. This is important because if I decide I want to add something to the feedback or change it, we need the app to provide the AI agent with both versions of the feedback so it can compare the two and understand how it needs to adjust the guidelines. For example, if I decide I want to change something about the posing in the image, I can adjust it and the AI will recognize that I changed the posing feedback, remove the parts of the guidelines that were affected by the previous feedback, and apply the new feedback appropriately so that the guidelines only reflect the updated feedback. 

I want you to add to the AI instructions for the Occasional tier guidelines that they are simply a pool of concepts and features that the user has reported that they like or dislike and their opinions on previous generations. The AI agent must be very selective with how it selects these features to include in the image generations and it must select ONLY if it really fits the concept of the image and will actually enhancement the image and add meaningfully to the narrative or aesthetic. It must be very critical of the features and concepts it selects from the Occasional tier and if there is even a slight hint of doubt that it doesn't fit the designed image, it should reject that concept to avoid including repetitive concepts or nonsense that doesn't fit into the image. 

Also add to the AI instructions that when it is designing experiments, it needs to develop as many experimental cases as it can think of to get comprehensive feedback from the user about all scenarios so that the AI agent can test the user's opinion on that variable from all angles. These experiments should also be designed to identify weaknesses with those changed variables so that the AI agent understand when it should be used and when it shouldn't be used. 

Take a look through the recent AI agent outputs and the concept trails. I found that it is still bringing up the "laundromat" idea way too often after the last edit where we removed the examples. Why is this a recurring theme? Why aren't these 6 initial concepts completely randomized? How else can we make sure the AI agent is not biased or swaying into selecting specific concepts over and over again and make it truly randomized concepts? 

I want you to verify that whenever the app is closed, it terminates the pod if it is still running. Also, I want to implement a feature that will scan the user's RunPod account and see if there are any other running pods and display it in the homescreen somewhere with the option to terminate each of those pods. This is so that I can make sure without having to manually check my runpod account that no pods are running when the app isn't actually using it to avoid unnecessary billing. 

Now, I realize we have the app look for the model info from Civitai, but currently, this only works for Civitai links. Is there a way to also just perform a search for non-Civitai links using the model name to get the info from Civitai? This should be a fallback for models that the app cannot get the info for using the link. Let's explore this more. 

Now, there is so much latency when I am scrolling and it is not smooth. This appeared after the comparison panel mods and fixes. What happened?

I have been getting this error: "✕ add_model url host 'civarchive.com' is not a known model host. The model must pull from huggingface.co / civitai.com / civitai.red / github.com." Is this an app side error where it cannot use model URLs directly from civarchive? Let's fix it.

I want to refine the Experiment feature. How can we make it better and more effective? One thing I am thinking is to make some sort of comparison tests so that the AI can change one variable to understand how it affects the image and what the user things about that variable change. With this comparison test, it should develop a baseline and experiment image and then the app should know somehow to display both of those images side by side as a part of that experiment. The AI needs to communicate with the app to do this. What do you think? How can we make this even better? Enhancements? Blind spots? Quality of life upgrades? 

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

Let's add a feature to explore the recipe database where it will just show me the list of models, loras, etc. that are stored and all the information that exists about them in the recipe database. 

Let's investigate a recent error that has come up a few times where the VRAM is 0. When I was looking at the pod on my RunPod account, I saw that the GPU utilization was 100%, VRAM was near 0, but the storage was actually filled at >24gb, which means the models were downloaded. Why did this error happen? How can we improve logging to diagnose this issue? Any ideas for fixes to both prevent it from happening in the future and fixing it in real time with the AI agent if it does happen?