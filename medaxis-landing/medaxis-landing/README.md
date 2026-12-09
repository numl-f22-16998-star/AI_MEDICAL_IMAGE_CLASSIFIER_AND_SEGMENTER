# Medaxis landing page

Open `index.html` directly in any modern browser, or serve this directory with `python -m http.server 8000` and visit `http://localhost:8000`. No JavaScript, build step, remote assets or third-party libraries required.

## Files
- `index.html`: semantic markup and all page copy.
- `styles.css`: single responsive stylesheet. Brand colors and typography are in `:root`.
- `assets/medaxis-logo.png`: horizontal lockup assembled from the supplied Medaxis logo.
- `assets/consultation-placeholder.svg`: original editable sample illustration, not a photo of actual clinicians.

## Before publishing
- Verify the actual business name, service list, appointment workflow and clinical credentials. The site describes a fictional primary-care offering, not verified Medaxis services.
- Replace the sample email (`hello@medaxis.example`), phone and address placeholders, and update email links. If your original application routes are available, replace appointment CTA targets with your real booking route (e.g. `/appointments/book`) and add real portal links only where needed.
- The current buttons navigate to the contact section; the email CTA opens a local mail client with a non-deliverable example address. There is no appointment backend, data collection or real booking confirmation.
- Replace the illustration with licensed clinic imagery if desired, update its alt text and remove the placeholder caption. Update the sample site description and footer.
- Add verified registration information, privacy notice, local emergency contact guidance, and other required policies appropriate to the real service before going live.

The design uses the uploaded landing page as inspiration for simple navigation, service presentation and prominent calls to action. The original content, colors, typography and arrangements were changed; fabricated statistics, testimonials and unverifiable availability claims were omitted.
