import re

def redact_text(text):
    print("Original Text (before redaction):", text)  # Debug statement

    # Apply redaction
    redacted_text, count = apply_direct_redaction(text)
    print("Redacted Text (after redaction):", redacted_text)  # Debug statement

    return redacted_text, count

def apply_direct_redaction(text):
    # Define patterns for all levels
    patterns = {
        r'(?i)(password:?\s*)(.*)': '[REDACTED]',
        r'(?i)(api\s?key:?\s*)(.*)': '[REDACTED]',
        r'(?i)(secret\s?key:?\s*)(.*)': '[REDACTED]',
        r'(?i)(name:?\s*)(.*)': '[REDACTED]',
        r'(?i)(address:?\s*)(.*)': '[REDACTED]',
        r'(?i)(registration\s?(no|number):?\s*)(.*)': '[REDACTED]',
        r'(?i)(phone\s?number:?\s*)(.*)': '[REDACTED]',
        r'(?i)(email:?\s*)(.*)': '[REDACTED]',
        r'(?i)(aadhar\s?(card)?\s?number:?\s*)(.*)': '[REDACTED]',
        r'(?i)(pan\s?(card)?\s?number:?\s*)(.*)': '[REDACTED]',
        r'(?i)(vehicle\s?(no|number):?\s*)(.*)': '[REDACTED]',
        r'(?i)(credit\s?card\s?number:?\s*)(.*)': '[REDACTED]',
    }
    total_count = 0
    for pattern, replacement in patterns.items():
        text, count = re.subn(pattern, replacement, text)
        total_count += count
    return text, total_count