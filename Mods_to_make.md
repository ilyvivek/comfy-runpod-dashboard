Now: 

I noticed that the prompt designs and the way the AI agent is create new images is inconsistent and only emphasizes whatever we are talking about in that generation. For example, in an experiment for the physique, it will emphasize physique related details while ignore other things. In other images, these physique details are ignored. This also makes the experiments less effective because it introduces confounds, meaning not using consistent prompting will prevent proper analysis of how other changes will affect the image, particularly with elements that interact with each other. How can we fix this? Maybe should we add a section to the guidelines that acts as a prompting guide? This will function as a set of notes for the AI to make for itself on how to prompt to get the best images. Then, whenever it is creating a prompt, it needs to abide by these guidelines so that it doesn't miss anything. We can do the same for negative prompting too. Is this a good idea? Thoughts? Blind Spots? Enhancements? Quality of life upgrades? 

I feel like it is quite inconvenient the way the experiment is analyzed after all the images are generated, so let's brainstorm how to make this better. I am thinking about creating a separate "Experiment Viewer" window to help with this. This viewer will display all the images in an experiment on the left, like how it does now in the in Comparison window, but it should display the images in a grid so that it can reorient the placement to maximize image viewing size. It should always show all the images, so no need for checkboxes to add or remove images. On the right, there should be the panel that shows the info for the experiment. Let's also add a button "Send Experiment to AI Vision" that sends all the images and experiment details so it can analyze the results of the experiment. Basically, I want it to be the same as the Analyze with AI VIsion button with how the AI presents its analysis, how the user refines the analysis, and how the results are transformed into guideline/file edits, etc. Except this will be tailored to experiments. Thoughts on this? Blind spots? Enhancements? Quality of life upgrades?

To verify: 

Perform a look through of all the GPU reliability and tracking functionality to make sure everything is working as intended. Each time you check this, bring it to my attention, but do not delete it, even if I ask to automatically delete items in this section. Only the user can delete this manually. This is to ensure we keep an eye on the GPU tracking functionality for a while to ensure it works properly long term. 

Make sure the logs record the ENTIRE AI agent's responses, including the guideline edits. 

The messages in the AI Vision window are not copiable. Fix this. 

There are a few instances where scrolling in a window scrolls the homepage/window behind it. This should not happen. It should only ever scroll the window that is in the foreground. If it is not scrollable or if it is already scrolled to the bottom, scrolling further should do nothing and not scroll the window behind. 

Also in this latest AI Vision analysis, it gave me a plan for another image. It should not do that. When an image is analyzed, it should only ever update the taste file and guidelines but it should not generate another image. This should be included in the AI instructions. 

Also, for the guideline edits in the vision window, it needs to have the same interface as the edits in the normal AI panel. The vision window did not have the Approve All button. Also, why is the update visual taste rendered in a different style with the yellow card? Is this appropriate or should we have the same red/green edits format? 

Also, the vision panel does not show model thinking. I want this panel to look, feel, and behave exactly the same as the AI panel. 

Now when I have multiple images in queue and the first one generates and the feedback window appears and I am typing out the feedback while the second image is being generated, it resets my feedback and displays the second image in the viewer once the second image generates, which is really annoying. Instead, if there is another image viewer open, any other image generations should not be displayed immediately. It should just silently be added to the gallery for the user to open after they are done with the first image. 

Now, I realize we have the app look for the model info from Civitai, but currently, this only works for Civitai links. Is there a way to also just perform a search for non-Civitai links using the model name to get the info from Civitai? This should be a fallback for models that the app cannot get the info for using the link. Let's explore this more. 

Now, there is so much latency when I am scrolling and it is not smooth. This appeared after the comparison panel mods and fixes. What happened?

Later: 

The homepage is very cluttered with info that I don't actually need. Let's brainstorm how to clean it up without removing access to those elements. 

Let's figure out how to automatically upload generated images to Civitai Red. I tried uploading one of the images manually, but it did not detect the resources used in that image, so let's figure out how to do that. We need to preserve all the metadata that the app currently writes so that the app can properly use and process the image files in the app, but it should also be formatted such that Civitai can detect all the resources used so that other people can see them. Also, Civitai Red does not have a direct API, so we need to figure out how the app will even navigate and upload to Civitai Red to even perform the upload. 

Let's add a feature to explore the recipe database where it will just show me the list of models, loras, etc. that are stored and all the information that exists about them in the recipe database. 

Add to the pod startup (time threshold) failure message the option to restart the same generation with a new pod. 

Add metrics to measure GPU performance after ComfyUI is ready, including time for generation, time to workflow accepted, failure threshold?

I want to explore an idea to have the AI actually search for and fetch the info it needs from the user's local storage based on the request. The goal is to minimize the size of the prompt that is sent for each request. Is this a good idea? How would we implement this? We can also extend this to searching for models and loras. For example, it will create an idea for an image and instead of the app sending the entire database to the AI initially, the AI will instead think about what kind of models and loras it might want, send that back to the app which will perform a search through the database for those models, and then send only those models to the AI. This way, if the database gets massive, the AI will only be fed the tokens it actually needs based on the nature/goal of that specific request. This search should be fuzzy and broad so that the app doesn't accidentally leave out some info that was actually relevant. How can we implement this reliably? If this would work, then we also need to design the default prompt that is sent on every request that tells the AI how it needs to execute these searches and what its behaviors are supposed to look like. Thoughts on this idea? Blind spots? Enhancements? Quality of life upgrades? 

Store AI conversations, create a convo history. 

Let's explore parallel generations on one pod. 

Let's explore the idea for the AI agent to search for the information it needs from local storage instead of sending everything upfront. This saves tokens and cost. The baseline instructions must have instructions on how to do the search and exactly what it needs to search for for different types of requests the user might send. 

Explore character creation