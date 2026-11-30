# Building the Documentation Showcase Presentation

This guide explains how to build the documentation showcase presentation from the Markdown source.

## Presentation File

**Source:** `docs/planning/publishing/DOCUMENTATION_SHOWCASE.md`

This is a [Marp](https://marp.app/) presentation written in Markdown with special directives for slides.

## Build Options

### Option 1: Marp CLI (Recommended)

#### Install Marp CLI

```bash
# Using npm
npm install -g @marp-team/marp-cli

# Using yarn
yarn global add @marp-team/marp-cli

# Using npx (no install required)
npx @marp-team/marp-cli --version
```

#### Generate PDF

```bash
# From repository root
marp docs/planning/publishing/DOCUMENTATION_SHOWCASE.md --pdf -o docs/planning/publishing/DOCUMENTATION_SHOWCASE.pdf

# Or use the build script
./docs/planning/publishing/build-presentation.sh
```

#### Generate HTML

```bash
marp docs/planning/publishing/DOCUMENTATION_SHOWCASE.md --html -o docs/planning/publishing/DOCUMENTATION_SHOWCASE.html
```

#### Generate PowerPoint

```bash
marp docs/planning/publishing/DOCUMENTATION_SHOWCASE.md --pptx -o docs/planning/publishing/DOCUMENTATION_SHOWCASE.pptx
```

### Option 2: VS Code Extension

1. Install the [Marp for VS Code](https://marketplace.visualstudio.com/items?itemName=marp-team.marp-vscode) extension
2. Open `docs/planning/publishing/DOCUMENTATION_SHOWCASE.md` in VS Code
3. Click the preview button or use `Ctrl+Shift+V`
4. Right-click preview → "Export Slide Deck" → Choose format (PDF/HTML/PPTX)

### Option 3: NPX (No Installation Required)

```bash
# Using npx (recommended for Fedora/Podman systems)
cd docs
npx -y @marp-team/marp-cli DOCUMENTATION_SHOWCASE.md --pdf --allow-local-files -o DOCUMENTATION_SHOWCASE.pdf

# Generate HTML
npx -y @marp-team/marp-cli DOCUMENTATION_SHOWCASE.md --html --allow-local-files -o DOCUMENTATION_SHOWCASE.html
```

### Option 4: Docker/Podman

**Note:** Podman has volume permission complexities on SELinux systems. Using npx (Option 3) is recommended.

```bash
# Docker
docker run --rm -v $PWD:/home/marp/app/ marpteam/marp-cli \
  docs/planning/publishing/DOCUMENTATION_SHOWCASE.md --pdf -o docs/planning/publishing/DOCUMENTATION_SHOWCASE.pdf

# Podman (may have permission issues - use npx instead)
# Volume mounting with Podman requires careful permission handling
```

### Option 5: Pandoc (Alternative)

If you prefer Pandoc to Marp:

```bash
# Install pandoc and LaTeX
sudo dnf install pandoc texlive-scheme-full  # Fedora
sudo apt install pandoc texlive-full         # Ubuntu/Debian

# Convert to PDF via beamer
pandoc docs/planning/publishing/DOCUMENTATION_SHOWCASE.md \
  -t beamer \
  -o docs/planning/publishing/DOCUMENTATION_SHOWCASE.pdf \
  --pdf-engine=xelatex

# Note: May need to remove Marp-specific frontmatter first
```

## Quick Start

### Using the Build Script

```bash
# Make script executable
chmod +x docs/planning/publishing/build-presentation.sh

# Build all formats (PDF, HTML, PPTX)
./docs/planning/publishing/build-presentation.sh --all

# Build PDF only (default)
./docs/planning/publishing/build-presentation.sh

# Build specific format
./docs/planning/publishing/build-presentation.sh --html
./docs/planning/publishing/build-presentation.sh --pptx
```

## Presentation Features

### Included Elements

- ✅ 40+ slides covering documentation journey
- ✅ Statistics and metrics with styled boxes
- ✅ Code examples (Turtle, SPARQL, Bash)
- ✅ Mermaid diagrams (auto-rendered in HTML/PDF)
- ✅ Two-column layouts
- ✅ Custom CSS styling
- ✅ Appendix with technical deep-dive (7 additional slides)

### Presentation Sections

1. **Title & Problem Statement** (Slides 1-2)
2. **Vision & Journey** (Slides 3-4)
3. **Metrics & Achievements** (Slides 5-10)
4. **SPARQL Query Examples** (Slides 11-12)
5. **Impact & Benefits** (Slide 13-14)
6. **Future: Knowledge Graph** (Slide 15)
7. **Future: LLM Integration** (Slides 16-19)
8. **Next Steps** (Slides 20-21)
9. **Lessons & Community** (Slides 22-23)
10. **Q&A** (Slide 24)
11. **Technical Appendix** (Slides 25-33)

## Customization

### Modify Theme

Edit the `<style>` section in the frontmatter:

```markdown
---
marp: true
theme: default  # Options: default, gaia, uncover
---
```

### Add Custom Styles

The presentation includes custom CSS for:
- `.metric` - Colored metric boxes
- `.columns` - Two-column layouts
- `section` - Global font sizing

### Add Diagrams

Mermaid diagrams are automatically rendered:

```markdown
```mermaid
graph LR
    A[Start] --> B[End]
```
```

## Presenting

### PDF Presentation
- Use any PDF viewer
- Works on all platforms
- Best for sharing and printing

### HTML Presentation
- Open in browser
- Navigate with arrow keys or click
- Press `F` for fullscreen
- Press `P` for presenter mode (notes)

### PowerPoint Presentation
- Import into PowerPoint/LibreOffice/Google Slides
- Editable after generation
- Best for corporate environments

## Tips for Presenting

### Suggested Flow (45-minute talk)
- **Intro** (5 min) - Slides 1-4: Problem and vision
- **Achievement** (10 min) - Slides 5-14: What we built
- **Demo** (10 min) - Slide 18: Live SPARQL queries
- **Future** (15 min) - Slides 15-21: Knowledge graph and LLM
- **Q&A** (5 min) - Slide 24

### For Technical Audience
- Include appendix slides (25-33) for deep dive
- Show live query demos from terminal
- Walk through ontology structure in Turtle

### For Management/Stakeholders
- Focus on slides 1-14 (impact and ROI)
- Skip technical appendix
- Emphasize time savings and developer productivity

## Troubleshooting

### Mermaid Diagrams Not Rendering

```bash
# Use Chrome/Chromium for rendering
marp docs/planning/publishing/DOCUMENTATION_SHOWCASE.md \
  --pdf \
  --allow-local-files \
  -o docs/planning/publishing/DOCUMENTATION_SHOWCASE.pdf
```

### Fonts Missing in PDF

Marp uses system fonts. Ensure you have:
- Sans-serif font (default: system UI font)
- Monospace font for code blocks

### Large File Size

```bash
# Optimize PDF size
marp docs/planning/publishing/DOCUMENTATION_SHOWCASE.md \
  --pdf \
  --pdf-notes \
  --pdf-outlines \
  -o docs/planning/publishing/DOCUMENTATION_SHOWCASE.pdf

# Then compress
gs -sDEVICE=pdfwrite -dCompatibilityLevel=1.4 -dPDFSETTINGS=/screen \
   -dNOPAUSE -dQUIET -dBATCH \
   -sOutputFile=docs/DOCUMENTATION_SHOWCASE_compressed.pdf \
   docs/planning/publishing/DOCUMENTATION_SHOWCASE.pdf
```

## Resources

- [Marp Official Site](https://marp.app/)
- [Marp CLI Documentation](https://github.com/marp-team/marp-cli)
- [Marp VS Code Extension](https://marketplace.visualstudio.com/items?itemName=marp-team.marp-vscode)
- [Mermaid Diagram Syntax](https://mermaid.js.org/)

## Example Output

After building, you'll have:

```
docs/
├── DOCUMENTATION_SHOWCASE.md         # Source (version controlled)
├── DOCUMENTATION_SHOWCASE.pdf        # PDF presentation
├── DOCUMENTATION_SHOWCASE.html       # HTML presentation
└── DOCUMENTATION_SHOWCASE.pptx       # PowerPoint (optional)
```

**Note:** Only commit the `.md` source to version control. Generate output formats as needed.
