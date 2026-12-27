# Gemini Web (Nano Banana) Recorded Selectors & Interactions

Source recording: `scripts/recorder/out/gemini-nano-banana-2026-12-27T03-54-02/` (`draft-script.json`, `recording.md`).

## 1. Navigation & Session
- **App URL:** `https://gemini.google.com/app`
- **Sign-in button (when signed out):** `role="button"`, name contains `Sign in`
- **New chat:** `a[data-test-id="side-nav-sparkle-button"]` (also `role="link"`, name contains `New chat`, within `Main actions menu` or `Gemini - new`)
- **Side navigation:** `role="side-navigation-content"`, within `Side Navigation`
- **Zero-state greeting / takeover:** `role="modular-zero-state"`, `role="zero-state-takeover-greeting"`

## 2. Model Picker & Mode Detection
- **Mode switcher button:** `button[data-test-id="bard-mode-switcher"]` (also `role="button"`, name contains `Open mode picker,`)
  - **`aria-label` format:** `"Open mode picker, currently Helium"` (or `Carbon`, `Neon`, `Auto`, etc.) — parse the model name after `"currently "`.
- **Mode options (inside picker menu):** `role="menuitemradio"` matching target mode name (`Helium`, `Carbon`, `Neon`, `Auto`).

## 3. Image Creation Mode & Tools
- **Tools button (`& tools`):** `role="button"`, name contains `& tools`
- **Create image toggle:** `role="gem-menu-item-content"` / `role="menuitemcheckbox"`, name contains `Create image` (within `options`)
- **Deselect Images chip/button:** `role="button"`, name contains `Deselect Images`
- **Image templates (when Create image is active):** `role="radio"`, name contains `Start with an`, within `Image templates`
- **Image generation controls:**
  - **Aspect ratio:** `role="button"`, name contains `Aspect ratio`
  - **Format:** `role="button"`, name contains `Format`
  - **Resolution:** `role="button"`, name contains `Resolution`

## 4. File / Reference Image Upload
- **Plus / Tools menu:** `role="button"`, name contains `& tools` (or `+` upload menu `ImagesUpload filesAdd from`)
- **Upload files:** `role="gem-menu-item-content"`, name contains `files` / `Upload files` (within `Upload files. Documents, data, code file`) — triggers native file chooser.

## 5. Prompt Input & Sending
- **Prompt box:** `div.ql-editor.textarea[contenteditable="true"]` (also `role="textbox"`, name contains `Enter a prompt` / `role="p"`, within `Enter a prompt for Gemini`)
- **Send message:** `button[aria-label*="Send message"]` or `Enter` key in prompt box.

## 6. Generation Progress & Response
- **Thinking / progress overlay:** `role="thinking-overlay"` (e.g., `"Weighing distinct atmospheric..."`, `"Synthesizing evening atmosphere..."`)
- **Response container:** `role="response-container"`
- **Generated image:** `role="img"`, name contains `, AI generated` (or `img` inside response container)

## 7. Post-Generation Image Actions
- **Try again:** `role="gem-menu-item-content"`, name contains `Try again` (within `Personalize Try again`)
- **Previous version:** `role="button"`, name contains `Previous version`
- **Context / overflow menu on generated image:**
  - **Copy image:** `role="gem-menu-item-content"`, name contains `Copy image` (within `Branch in new chat Copy image Download image`)
  - **Download image:** `role="gem-menu-item-content"` or `role="menuitem"`, name contains `Download image` (within `Branch in new chat Copy image Download image`)
- **Lightbox / expanded image view:**
  - **Expansion dialog:** `role="expansion-dialog"`, within `Lightbox showing the image in a larger view`
  - **Lightbox toolbar:** `role="menuitem"` within `Download Copy Share Animate`:
    - `Download`
    - `Copy`
    - `Animate`

## 8. Follow-up & Edit Interactions
- **Describe your edit (lightbox / follow-up):** `role="textbox"`, name contains `Describe your edit`
- **Describe this image (follow-up prompt):** `role="p"`, name contains `Describe this image`, within `Enter a prompt for Gemini`
- **Suggestion chips:** `role="mat-basic-chip"`
- **Theme switcher (recorded):** `role="menuitemradio"`, name contains `Dark`, within `System Light Dark`
