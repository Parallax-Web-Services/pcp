# White labeling a panel

Open **Branding** as an operator. Enter a panel name, then review the live sign-in preview. **Save branding** applies the changes across this installation. Visitors see the name, welcome message and optional support email before signing in. Existing sessions see the changes when they next load a page.

The short name fits the navigation and sign-in form. Leave it blank to use the full panel name. The optional organization appears underneath it. Leaving the support email blank hides the help link. The accent color drives primary buttons, links and active navigation. The panel chooses black or white button text for contrast.

Upload a PNG or JPEG for the logo or use the first letter of the short name. A logo can be 16 to 1024 pixels on each side and up to 512 KB. The optional square favicon can be 16 to 512 pixels and up to 128 KB. Without a separate favicon the browser uses the logo. A newly uploaded image replaces the previous one. To remove an image, select its removal checkbox and save without a replacement.

**Restore default branding** removes the saved identity, support details and both images after confirmation. This returns the installation to its built-in PCP appearance.

## Installation

Apply the Laravel migrations before opening the editor. The panel stores the settings and re-encoded PNGs in one row of the panel database. Include that database in backups. PHP GD is needed for uploads. The letter mark and text settings work without GD.

The sign-in page serves the selected images and generated theme from the same origin. Route requests under `/brand/` and `/branding` through Laravel. Guests can retrieve current public brand assets. Only active operators may edit settings. No custom scripts, raw stylesheets, remote image URLs or SVG uploads are accepted.

Branding affects the panel shell, page titles, sign-in, client accounts and the editor’s browser title and favicon. It leaves hosted site content, DNS, control panel hostnames, client permissions, mail identities and separately named tools such as Infinity Builder unchanged.
