# Link Tool Test Notes

This document lists suggested checks for Link Tool behavior. It may need further review by the project team.

## Suggested Checks

1. Invalid URL: a URL without `http://` or `https://` should fail validation.
2. General article page: extraction should return readable title and body text when available.
3. Product page: extraction should return product text without raw HTML tags.
4. Unavailable page: known 404 pages should return a failed payload.
5. Unsupported content: PDF or non-HTML content should fail clearly.
6. URL normalization: tracking parameters should be removed while meaningful query parameters remain.
7. Retry session: tests should confirm retry-enabled request sessions can be built.

## Safety Note

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.
