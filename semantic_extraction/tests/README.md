# Semantic Extraction Test Samples

This document describes intended semantic extraction test themes. It may need further review by the project team.

## Test Themes

- Product claims that imply treatment, cure, or disease prevention.
- Vague scientific claims without specific evidence.
- Label-like content containing product names, ingredients, usage, warnings, and notices.
- Claims with possible red flags.
- Schema contract validation for entities, claims, evidence mentions, and label information.

## Example Text

```text
This product can cure chronic disease and is clinically proven.
```

Expected behavior:

- At least one claim should be extracted.
- Possible red flags may include treatment or vague scientific claim indicators.
- The output should follow the schema in `extraction/schemas.py`.

## Safety Note

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.
