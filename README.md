# GitHub Pages Deployment

This repository is configured to publish the root website on GitHub Pages.

## Publishing

- The site entrypoint is `index.html` at the repository root.
- GitHub Actions deploys the repository root when `main` is pushed.
- If you prefer a manual GitHub Pages setup, configure Pages in repository settings to publish from the `main` branch and the root folder.

## Notes

- `.nojekyll` is included so GitHub Pages does not ignore files or folders that begin with `_`.
- `index.txt` and the `yieldscope-website` folder are present for reference only; the published site uses the root `index.html` page.
