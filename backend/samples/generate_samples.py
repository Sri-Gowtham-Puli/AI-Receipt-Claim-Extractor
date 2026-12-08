"""
Generate realistic sample receipt images (PNG/JPG) and PDFs for demonstration and automated testing.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import pymupdf as fitz

SAMPLES_DIR = Path(__file__).resolve().parent


def create_sample_restaurant_png(out_path: Path) -> Path:
    img = Image.new("RGB", (680, 820), color=(252, 252, 250))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    lines = [
        "ABC RESTAURANT",
        "42 MG Road, Bengaluru",
        "----------------------------------------",
        "TAX INVOICE",
        "Receipt No: RCP1025",
        "Date: 2026-12-04",
        "Purpose: Business Lunch with Client",
        "----------------------------------------",
        "1x Masala Dosa               INR 220.00",
        "2x Filter Coffee             INR 140.00",
        "1x Veg Pulao                 INR  90.00",
        "----------------------------------------",
        "Subtotal:                    INR 450.00",
        "GST (Tax):                   INR  50.00",
        "Grand Total:                 INR 500.00",
        "----------------------------------------",
        "Payment Method: UPI (GPay)",
        "Thank you for dining with us!",
    ]

    y = 36
    for idx, line in enumerate(lines):
        # Draw dark crisp text scaled cleanly by repeating or spacing
        draw.text((48, y), line, fill=(20, 20, 25), font=font)
        y += 38 if idx < 2 else 34

    # Upscale 2x so default bitmap font is large and crisp for OCR
    upscaled = img.resize((1360, 1640), Image.Resampling.BICUBIC)
    upscaled.save(out_path, format="PNG")
    return out_path


def create_sample_transport_jpg(out_path: Path) -> Path:
    img = Image.new("RGB", (640, 620), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    lines = [
        "CITY CAB SERVICES",
        "Trip Receipt # CAB-88412",
        "Date: 2026-12-02",
        "Pickup: Airport Terminal 1",
        "Drop: Tech Park Phase 2",
        "----------------------------------------",
        "Base Fare:                   INR 1150.00",
        "Tax:                         INR   60.00",
        "Total Amount:                INR 1210.00",
        "Payment Method: Credit Card",
    ]
    y = 40
    for line in lines:
        draw.text((40, y), line, fill=(15, 15, 15), font=font)
        y += 42

    upscaled = img.resize((1280, 1240), Image.Resampling.BICUBIC)
    upscaled.save(out_path, format="JPEG", quality=92)
    return out_path


def create_sample_invoice_pdf(out_path: Path) -> Path:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    text = (
        "APEX OFFICE SUPPLIES PVT LTD\n"
        "Invoice No: INV-2026-309\n"
        "Date: 2026-12-01\n"
        "Purpose: Printer toner and A4 paper for Q4 audit\n\n"
        "Items:\n"
        "1. Laser Printer Toner Cartridge   1 x 1800.00\n"
        "2. A4 Bond Paper Reams             2 x  350.00\n\n"
        "Subtotal: INR 2500.00\n"
        "Tax (GST): INR 450.00\n"
        "Total Amount: INR 2950.00\n"
        "Payment Method: Bank Transfer\n"
    )
    page.insert_text((50, 72), text, fontsize=13, fontname="helv")
    doc.save(str(out_path))
    doc.close()
    return out_path


def generate_all() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    create_sample_restaurant_png(SAMPLES_DIR / "sample_restaurant_receipt.png")
    create_sample_transport_jpg(SAMPLES_DIR / "sample_transport_receipt.jpg")
    create_sample_invoice_pdf(SAMPLES_DIR / "sample_office_invoice.pdf")


if __name__ == "__main__":
    generate_all()
    print(f"Sample receipts generated in {SAMPLES_DIR}")
