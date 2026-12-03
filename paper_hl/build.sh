#!/bin/sh
# Builds, for each target journal, the named manuscript and the double-anonymised version, plus title pages and cover letters.
#   IRFA:  main.pdf, main_anon.pdf, title_page.pdf, cover_letter.pdf
#   JFM:   main_jfm.pdf, main_jfm_anon.pdf, title_page_jfm.pdf, cover_letter_jfm.pdf
set -e
cd "$(dirname "$0")"
b() { # jobname, definitions
  pdflatex -interaction=nonstopmode -jobname="$1" "$2\\input{main}" >/dev/null
  bibtex "$1" >/dev/null
  pdflatex -interaction=nonstopmode -jobname="$1" "$2\\input{main}" >/dev/null
  pdflatex -interaction=nonstopmode -jobname="$1" "$2\\input{main}" >/dev/null
}
b main ''
b main_anon '\def\anon{1}'
b main_jfm '\def\jfm{1}'
b main_jfm_anon '\def\jfm{1}\def\anon{1}'
for f in title_page title_page_jfm cover_letter cover_letter_jfm; do pdflatex -interaction=nonstopmode "$f" >/dev/null; done
