"""Create five synthetic receipts with known answers; no real personal data."""

import json
from pathlib import Path

from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = [
    {
        "filename": "01-cafe.png",
        "merchant_name": "Corner Cafe",
        "date": "2026-12-08",
        "line_items": [
            {"name": "Coffee", "price": "120.00"},
            {"name": "Sandwich", "price": "180.00"},
        ],
        "tax": "15.00",
        "tip": None,
        "total_amount": "315.00",
        "currency": "INR",
    },
    {
        "filename": "02-market.jpg",
        "merchant_name": "Green Market",
        "date": "2026-12-07",
        "line_items": [{"name": "Apples", "price": "80.00"}, {"name": "Bread", "price": "45.00"}],
        "tax": None,
        "tip": None,
        "total_amount": "125.00",
        "currency": "INR",
    },
    {
        "filename": "03-diner.jpeg",
        "merchant_name": "Harbor Diner",
        "date": "2026-12-06",
        "line_items": [{"name": "Pasta", "price": "12.00"}, {"name": "Juice", "price": "3.00"}],
        "tax": "1.50",
        "tip": "2.00",
        "total_amount": "18.50",
        "currency": "USD",
    },
    {
        "filename": "04-bookshop.pdf",
        "merchant_name": "Chapter Books",
        "date": "2026-12-05",
        "line_items": [
            {"name": "Notebook", "price": "100.00"},
            {"name": "Discount", "price": "-10.00"},
        ],
        "tax": "4.50",
        "tip": None,
        "total_amount": "94.50",
        "currency": "INR",
    },
    {
        "filename": "05-multipage.pdf",
        "merchant_name": "City Stationery",
        "date": "2026-12-04",
        "line_items": [
            {"name": "Paper", "price": "200.00"},
            {"name": "Pens", "price": "50.00"},
            {"name": "Folders", "price": "60.00"},
            {"name": "Stapler", "price": "90.00"},
        ],
        "tax": "20.00",
        "tip": None,
        "total_amount": "420.00",
        "currency": "INR",
    },
]


def font(size):
    for name in ["C:/Windows/Fonts/consola.ttf", "DejaVuSansMono.ttf"]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def draw_page(sample, items, page_number=1, page_count=1):
    image = Image.new("RGB", (900, 1100), "#fffef9")
    draw = ImageDraw.Draw(image)
    title_font, body_font, small_font = font(42), font(30), font(22)
    draw.text((65, 55), sample["merchant_name"], fill="black", font=title_font)
    draw.text((65, 120), "PAYMENT RECEIPT", fill="black", font=body_font)
    draw.text((65, 175), f"Date: {sample['date']}", fill="black", font=body_font)
    draw.text((65, 220), f"Currency: {sample['currency']}", fill="black", font=body_font)
    draw.text(
        (65, 265),
        f"Receipt R-100{SAMPLES.index(sample) + 1} | Page {page_number}/{page_count}",
        fill="black",
        font=small_font,
    )
    draw.line((65, 315, 835, 315), fill="black", width=2)
    draw.text((65, 335), "ITEM", fill="black", font=body_font)
    draw.text((600, 335), "LINE TOTAL", fill="black", font=body_font)
    y = 395
    for item in items:
        draw.text((65, y), item["name"], fill="black", font=body_font)
        draw.text((650, y), item["price"], fill="black", font=body_font)
        y += 60
    draw.line((65, y + 10, 835, y + 10), fill="black", width=2)
    if page_number == page_count:
        y += 45
        for label, key in [("Tax", "tax"), ("Tip", "tip"), ("GRAND TOTAL", "total_amount")]:
            if sample[key] is not None:
                draw.text((65, y), label, fill="black", font=body_font)
                draw.text((650, y), sample[key], fill="black", font=body_font)
                y += 60
        draw.text((65, y + 25), "PAID BY CARD", fill="black", font=body_font)
    else:
        draw.text((65, y + 60), "Continued on next page", fill="black", font=body_font)
    draw.text((65, 1025), "Synthetic sample - no real transaction", fill="#555555", font=small_font)
    return image


def main():
    output = ROOT / "samples"
    output.mkdir(exist_ok=True)
    for sample in SAMPLES:
        if sample["filename"] == "05-multipage.pdf":
            pages = [
                draw_page(sample, sample["line_items"][:2], 1, 2),
                draw_page(sample, sample["line_items"][2:], 2, 2),
            ]
            pages[0].save(output / sample["filename"], save_all=True, append_images=pages[1:])
        else:
            draw_page(sample, sample["line_items"]).save(output / sample["filename"])
    (output / "expected.json").write_text(json.dumps(SAMPLES, indent=2), encoding="utf-8")
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Recipients"
    ws.append(["Name", "Email", "Department"])
    ws.append(["Finance Lead", "finance@example.com", "Finance"])
    ws.append(["Operations Manager", "ops@example.com", "Operations"])
    ws.append(["Bad Entry", "not-an-email", "Audit"])
    wb.save(output / "recipients.xlsx")
    print("Created five synthetic receipts, expected.json, and recipients.xlsx in samples/.")


if __name__ == "__main__":
    main()
