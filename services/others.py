import tempfile
import pypandoc
from .txt import redact_text

def process_other_file(file_path, file_ext):
    """
    Handle less common file types like .odt, .html, .epub, .md, and .rtf.
    Convert them to plain text, redact the text, and save them in the same format.
    file_path must already point to a saved file on disk.
    """
    if file_ext == '.odt':
        return process_odt_file(file_path)
    elif file_ext == '.html':
        return process_html_file(file_path)
    elif file_ext == '.md':
        return process_md_file(file_path)
    elif file_ext == '.epub':
        return process_epub_file(file_path)
    elif file_ext == '.rtf':
        return process_rtf_file(file_path)
    else:
        raise ValueError(f"Unsupported file format: {file_ext}")

def process_odt_file(file_path):
    """
    Handle ODT files by converting via Pandoc and redacting the text.
    """
    text_content = pypandoc.convert_file(file_path, 'plain', format='odt')

    redacted_text, count = redact_text(text_content)

    temp_output_file = tempfile.NamedTemporaryFile(delete=False, suffix='.odt')
    temp_output_file.write(redacted_text.encode('utf-8'))
    temp_output_file.close()

    return temp_output_file.name, count

def process_html_file(file_path):
    """
    Handle HTML files by converting via Pandoc and redacting the text.
    """
    text_content = pypandoc.convert_file(file_path, 'plain', format='html')
    redacted_text, count = redact_text(text_content)

    temp_output_file = tempfile.NamedTemporaryFile(delete=False, suffix='.html')
    temp_output_file.write(redacted_text.encode('utf-8'))
    temp_output_file.close()

    return temp_output_file.name, count

def process_md_file(file_path):
    """
    Handle Markdown files by converting via Pandoc and redacting the text.
    """
    text_content = pypandoc.convert_file(file_path, 'plain', format='md')
    redacted_text, count = redact_text(text_content)

    temp_output_file = tempfile.NamedTemporaryFile(delete=False, suffix='.md')
    temp_output_file.write(redacted_text.encode('utf-8'))
    temp_output_file.close()

    return temp_output_file.name, count

def process_epub_file(file_path):
    """
    Handle EPUB files by converting via Pandoc and redacting the text.
    """
    text_content = pypandoc.convert_file(file_path, 'plain', format='epub')
    redacted_text, count = redact_text(text_content)

    temp_output_file = tempfile.NamedTemporaryFile(delete=False, suffix='.epub')
    temp_output_file.write(redacted_text.encode('utf-8'))
    temp_output_file.close()

    return temp_output_file.name, count

def process_rtf_file(file_path):
    """
    Handle RTF files by converting via Pandoc and redacting the text.
    """
    text_content = pypandoc.convert_file(file_path, 'plain', format='rtf')
    redacted_text, count = redact_text(text_content)

    temp_output_file = tempfile.NamedTemporaryFile(delete=False, suffix='.rtf')
    temp_output_file.write(redacted_text.encode('utf-8'))
    temp_output_file.close()

    return temp_output_file.name, count