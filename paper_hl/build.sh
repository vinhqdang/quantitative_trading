#!/bin/sh
# Builds the named manuscript (main.pdf) and the double-anonymised version (main_anon.pdf), plus title_page.pdf.
set -e
cd "$(dirname "$0")"
pdflatex -interaction=nonstopmode main >/dev/null; bibtex main >/dev/null; pdflatex -interaction=nonstopmode main >/dev/null; pdflatex -interaction=nonstopmode main >/dev/null
pdflatex -interaction=nonstopmode -jobname=main_anon '\def\anon{1}\input{main}' >/dev/null; bibtex main_anon >/dev/null; pdflatex -interaction=nonstopmode -jobname=main_anon '\def\anon{1}\input{main}' >/dev/null; pdflatex -interaction=nonstopmode -jobname=main_anon '\def\anon{1}\input{main}' >/dev/null
pdflatex -interaction=nonstopmode title_page >/dev/null
