# Link Tool Test Notes

Suggested first-version checks:

1. Invalid URL
   - `python main.py --url "example.com/article"`
   - Expected: CLI reports input error because the URL is missing `http://` or `https://`.

2. General article page
   - Use a public news or blog article.
   - Expected: `status` is `success`, title is populated when available, and body text is readable.

3. Product introduction page
   - Use a public product page.
   - Expected: product text is extracted without raw HTML tags.

4. Unavailable page
   - Use a known 404 URL.
   - Expected: `status` is `failed` with a clear error message.

5. Extraction failure
   - Use a page that is not HTML or has almost no readable text.
   - Expected: `status` is `failed`.

6. URL normalization
   - Use a URL with `utm_source`, `guccounter`, and a normal query such as `id=123`.
   - Expected: tracking parameters are removed, normal query parameters are preserved.

7. Retry session
   - Run unit tests to confirm a retry-enabled `requests.Session` can be built.
