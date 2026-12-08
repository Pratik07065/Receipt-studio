# Synthetic receipt fixtures

These are generated test receipts, not real transactions or personal data.

| File | Scenario |
| --- | --- |
| [01-cafe.png](01-cafe.png) | PNG with two items and explicit tax |
| [02-market.jpg](02-market.jpg) | JPG with absent tax/tip |
| [03-diner.jpeg](03-diner.jpeg) | JPEG with USD currency, tax, and tip |
| [04-bookshop.pdf](04-bookshop.pdf) | PDF with a negative discount |
| [05-multipage.pdf](05-multipage.pdf) | One receipt over two PDF pages |

[expected.json](expected.json) contains the known answers. Regenerate all fixtures from the project root with `python -m scripts.generate_samples`. Live comparisons use `python -m scripts.check_live` while the backend is running.

