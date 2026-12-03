"""Build the Journal of Futures Markets submission package in paper_hl/submission_jfm/.

Produces one self-contained, anonymised LaTeX file (all sections and the bibliography inlined; standard
article class) with PNG figures, its compiled PDF, the title page and the cover letter. The anonymous
and named branches of main.tex are resolved here, so the .tex file holds no author details.

Usage: python3 paper_hl/make_submission.py   (run build.sh first so main_jfm_anon.bbl and the letters exist)
"""
import re, shutil, subprocess, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "submission_jfm"
FLAGS = {"anon": True, "jfm": True}


def resolve(s):
    """Resolve \\ifdefined\\anon|jfm ... [\\else ...] \\fi (no nesting) for FLAGS."""
    pat = re.compile(r"\\ifdefined\\(anon|jfm)(.*?)\\fi", re.S)
    def sub(m):
        body = m.group(2)
        a, _, b = body.partition("\\else")
        return a if FLAGS[m.group(1)] else b
    out = pat.sub(sub, s)
    assert "\\ifdefined" not in out
    return out


def flatten(s):
    return re.sub(r"\\input\{(sections/[^}]+)\}", lambda m: (HERE / (m.group(1) + ".tex")).read_text(), s)


def main():
    OUT.mkdir(exist_ok=True)
    src = (HERE / "main.tex").read_text()
    abstract = re.search(r"\\begin\{abstract\}.*?\\end\{abstract\}", src, re.S).group(0)
    kw = re.search(r"\\begin\{keyword\}(.*?)\\end\{keyword\}", src, re.S).group(1)
    kws, jel = [x.strip() for x in kw.split("\\\\")]
    kws = kws.replace("\\sep", ";")
    jel = jel.replace("\\sep", ";")
    title = re.search(r"\\title\{(.*?)\}\n", src, re.S).group(1)
    body = src[src.index("\\end{frontmatter}") + len("\\end{frontmatter}"): src.index("\\bibliographystyle")]
    body = resolve(flatten(body))
    body = body.replace("\\appendix\n", "\\appendix\n")
    for n in ("fig1_xpl_timeline", "fig2_alarm_load", "fig3_calibration", "fig4_ring_screen"):
        body = body.replace(f"figures/{n}.pdf", f"{n}.png")
    bbl = (HERE / "main_jfm_anon.bbl").read_text()
    tex = r"""\documentclass[12pt]{article}
\usepackage[margin=1in]{geometry}
\usepackage{amsmath}
\usepackage{booktabs}
\usepackage{tabularx}
\usepackage{graphicx}
\usepackage{placeins}
\usepackage[authoryear,round]{natbib}
\usepackage[hidelinks]{hyperref}
\usepackage{xurl}
\newcolumntype{L}[1]{>{\raggedright\arraybackslash}p{#1\textwidth}}
\newcolumntype{R}[1]{>{\raggedleft\arraybackslash}p{#1\textwidth}}
\newcolumntype{C}[1]{>{\centering\arraybackslash}p{#1\textwidth}}
\sloppy
\setlength{\tabcolsep}{3pt}
\begin{document}
\title{""" + title + r"""}
\date{}
\maketitle
""" + abstract + r"""

\noindent\textbf{Keywords:} """ + kws + r""".\\
\noindent\textbf{JEL classification:} """ + jel + r""".
""" + body + "\n" + bbl + "\n\\end{document}\n"
    (OUT / "manuscript.tex").write_text(tex)
    for n in ("fig1_xpl_timeline", "fig2_alarm_load", "fig3_calibration", "fig4_ring_screen"):
        subprocess.run(["pdftoppm", "-r", "300", "-png", "-singlefile", str(HERE / "figures" / f"{n}.pdf"), str(OUT / n)], check=True)
    for _ in range(2):
        subprocess.run(["pdflatex", "-interaction=nonstopmode", "manuscript.tex"], cwd=OUT, check=True, stdout=subprocess.DEVNULL)
    pdf = OUT / "JFM_manuscript_anonymised.pdf"
    shutil.copy(OUT / "manuscript.pdf", pdf)
    shutil.copy(HERE / "title_page_jfm.pdf", OUT / "JFM_title_page.pdf")
    shutil.copy(HERE / "cover_letter_jfm.pdf", OUT / "JFM_cover_letter.pdf")
    with zipfile.ZipFile(OUT / "JFM_LaTeX_source.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(OUT / "manuscript.tex", "manuscript.tex")
        for n in ("fig1_xpl_timeline", "fig2_alarm_load", "fig3_calibration", "fig4_ring_screen"):
            z.write(OUT / f"{n}.png", f"{n}.png")
    for e in ("aux", "log", "out", "pdf"):
        if e != "pdf":
            (OUT / f"manuscript.{e}").unlink(missing_ok=True)
    (OUT / "manuscript.pdf").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
