import argparse
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path


def normalized(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def extract(pdf):
    command = shutil.which('pdftotext')
    poppler_error = None
    if command:
        try:
            result = subprocess.run(
                [command, '-layout', '-enc', 'UTF-8', str(pdf), '-'],
                capture_output=True, check=True, timeout=45,
            )
            pages = result.stdout.decode('utf-8').split('\f')
            if len(pages) > 1 and not pages[-1].strip():
                pages.pop()
            return pages
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            poppler_error = exc

    try:
        import fitz
    except ImportError as exc:
        raise RuntimeError('PDF extraction unavailable. Use the case PDF tool.') from (poppler_error or exc)
    with fitz.open(pdf) as document:
        return [page.get_text(sort=True) for page in document]


def windows(pages, query):
    matches = 0
    for number, lines in enumerate(pages, 1):
        covered_until = 0
        for index, line in enumerate(lines):
            if index < covered_until or query not in normalized(line):
                continue
            start = max(0, index - 2)
            covered_until = min(len(lines), index + 3)
            yield number, [row.rstrip()[:400] for row in lines[start:covered_until]]
            matches += 1
            if matches == 2:
                return


def main():
    parser = argparse.ArgumentParser(description='Find short, page-labeled windows in a PDF text layer.')
    parser.add_argument('pdf', type=Path)
    parser.add_argument('terms', nargs='+')
    args = parser.parse_args()
    if not args.pdf.is_file() or args.pdf.suffix.lower() != '.pdf':
        parser.error('give an existing PDF file')
    queries = [normalized(term) for term in args.terms]
    if not all(queries):
        parser.error('search terms must have text')
    try:
        pages = [p.splitlines() for p in extract(args.pdf.resolve())]
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'{args.pdf.name}: {exc}', file=sys.stderr)
        return 2

    print(f'{args.pdf.name} | PDF pages {len(pages)} | text-layer locators')
    if not any(line.strip() for page in pages for line in page):
        print('No extractable text. Inspect rendered pages and use OCR if needed.')
        return 0
    for term, query in zip(args.terms, queries):
        hits = list(windows(pages, query))
        if not hits:
            print(f'[{term}] No text-layer hit. Try a variant or inspect the relevant page.')
        for page_number, lines in hits:
            print(f'[{term}] PDF page {page_number}')
            print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    sys.exit(main())
