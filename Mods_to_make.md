Now: 



To verify: 

Perform a look through of all the GPU reliability and tracking functionality to make sure everything is working as intended. Each time you check this, bring it to my attention, but do not delete it, even if I ask to automatically delete items in this section. Only the user can delete this manually. This is to ensure we keep an eye on the GPU tracking functionality for a while to ensure it works properly long term. 

Add this to the AI instructions: For every experiment that is designed, it must first think through everything that needs to be tested, every angle, every scenario, even every model/loras, etc. Then, if the AI agent decides to only test a few of them in that set of tests, it should note what else it needs to test in its output and present the guidelines edits so that future experiment ideas are tracked. For example, if I ask to experiment with posing, the AI agent needs to think of every pose possible in various scenarios, models, etc. It is very difficult to test everything in the same experiment, but it would be a waste to lose those ideas when the conversation is cleared, so in its output it should present the future experiment ideas as guidelines edits (red/green edits) so those ideas are saved for future experiments. The reason for this is because I asked to experiment with the breasts and there are a lot of models and loras that target the look of the breasts, but only so many can be tested at a time. So, the AI agent needs to consider every one of the models/loras and other things too that concern the breasts, design the current experiment, and create the guideline edits to track any experiments and considerations that are not tested in the current session. Is this a good idea? Any blind spots or enhancements? How would the output work with having to output both the plan for the experiment and the guideline edits? Is that possible? Does the app handle this already?

Also, add to the instructions that when it is designing the experiments, it needs to make sure the element being tested in clearly visible so that the user can properly analyze it. If that means having to put certain elements in the image multiple times, like multiple women from different angles if testing the physique for example, so be it. The goal here is not to be as cinematic or good looking as possible with the images, but to make the experimental variables as clear as possible for proper analysis. 

Let's add the Generation Queue with all the queued images and jobs to the snapshot that is sent to the AI so that it can also see what was enqueued. 

I noticed that there is a difference in the UI between when I start a generation with the AI agent and manually with the "Launch Pod" button, like the four lights above the logs. In fact, there are some things, logs, etc. that exist when the AI agent starts the generation but missing when "Launch Pod" button, and vice versa. I want you to merge the two so that both show all the features, logs, UI elements, etc. 

Is there a guard in the app that prevents duplicate image generations with the same prompt, models, etc.? Remove this. This is detrimental to experiments and if there is a duplicate when there shouldn't be, it is considered a failure of the AI agent and AI instructions, not the app, so the remedy should be to fix the AI agent, not create an app guard. 

Now when I have multiple images in queue and the first one generates and the feedback window appears and I am typing out the feedback while the second image is being generated, it resets my feedback and displays the second image in the viewer once the second image generates, which is really annoying. Instead, if there is another image viewer open, any other image generations should not be displayed immediately. It should just silently be added to the gallery for the user to open after they are done with the first image. 

Let's fix the "Native clipboard copy returned false" error so that any text that is copied from the app copies to the native clipboard like any other text in any other app. 

I want you to add to the AI instructions for the Occasional tier guidelines that they are simply a pool of concepts and features that the user has reported that they like or dislike and their opinions on previous generations. The AI agent must be very selective with how it selects these features to include in the image generations and it must select ONLY if it really fits the concept of the image and will actually enhancement the image and add meaningfully to the narrative or aesthetic. It must be very critical of the features and concepts it selects from the Occasional tier and if there is even a slight hint of doubt that it doesn't fit the designed image, it should reject that concept to avoid including repetitive concepts or nonsense that doesn't fit into the image. 

Also add to the AI instructions that when it is designing experiments, it needs to develop as many experimental cases as it can think of to get comprehensive feedback from the user about all scenarios so that the AI agent can test the user's opinion on that variable from all angles. These experiments should also be designed to identify weaknesses with those changed variables so that the AI agent understand when it should be used and when it shouldn't be used. 

Take a look through the recent AI agent outputs and the concept trails. I found that it is still bringing up the "laundromat" idea way too often after the last edit where we removed the examples. Why is this a recurring theme? Why aren't these 6 initial concepts completely randomized? How else can we make sure the AI agent is not biased or swaying into selecting specific concepts over and over again and make it truly randomized concepts? 

Now, I realize we have the app look for the model info from Civitai, but currently, this only works for Civitai links. Is there a way to also just perform a search for non-Civitai links using the model name to get the info from Civitai? This should be a fallback for models that the app cannot get the info for using the link. Let's explore this more. 

Now, there is so much latency when I am scrolling and it is not smooth. This appeared after the comparison panel mods and fixes. What happened?

Also, when I asked for another image while one was being generated, it created a very similar prompt, reused the same models and loras, and queued the image. It needs to generate images that are unique without repetition. But, it was able to run through the queue continuously and generate all the image that were queued. We just need to get it to create new images that are unique and developed independently. 

Now when I create an image with the AI agent while the pod is already running with models loaded, the agent is simply reusing those models. I don't want that. I want each image to be designed independently with no consideration of the previous models in the pod. If that means more models need to be loaded and use different models are used, that is fine. I just want each image to be designed and models/loras to be selected to optimize the selection for that specific image, not for previous images. It should also not simply repeat the same prompt and send the same prompt/image to the queue a second time. It needs to generate a new image from scratch each time. 

Later: 

The homepage is very cluttered with info that I don't actually need. Let's brainstorm how to clean it up without removing access to those elements. 

Let's figure out how to automatically upload generated images to Civitai Red. I tried uploading one of the images manually, but it did not detect the resources used in that image, so let's figure out how to do that. We need to preserve all the metadata that the app currently writes so that the app can properly use and process the image files in the app, but it should also be formatted such that Civitai can detect all the resources used so that other people can see them. Also, Civitai Red does not have a direct API, so we need to figure out how the app will even navigate and upload to Civitai Red to even perform the upload. 

Let's add a feature to explore the recipe database where it will just show me the list of models, loras, etc. that are stored and all the information that exists about them in the recipe database. 

Add to the pod startup (time threshold) failure message the option to restart the same generation with a new pod. 

Add metrics to measure GPU performance after ComfyUI is ready, including time for generation, time to workflow accepted, failure threshold?

I want to explore an idea to have the AI actually search for and fetch the info it needs from the user's local storage based on the request. The goal is to minimize the size of the prompt that is sent for each request. Is this a good idea? How would we implement this? We can also extend this to searching for models and loras. For example, it will create an idea for an image and instead of the app sending the entire database to the AI initially, the AI will instead think about what kind of models and loras it might want, send that back to the app which will perform a search through the database for those models, and then send only those models to the AI. This way, if the database gets massive, the AI will only be fed the tokens it actually needs based on the nature/goal of that specific request. This search should be fuzzy and broad so that the app doesn't accidentally leave out some info that was actually relevant. How can we implement this reliably? If this would work, then we also need to design the default prompt that is sent on every request that tells the AI how it needs to execute these searches and what its behaviors are supposed to look like. Thoughts on this idea? Blind spots? Enhancements? Quality of life upgrades? 

Store AI conversations, create a convo history. 