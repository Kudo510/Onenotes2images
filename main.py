import fitz  # PyMuPDF
from typing import List, Dict, Tuple
import re


def detect_line_indent(line_text: str, line_bbox: Tuple[float, float, float, float]) -> Dict:
    """
    Detect if a line is indented (tabbed) or not.

    Args:
        line_text: The text content of the line
        line_bbox: Bounding box (x0, y0, x1, y1) of the line

    Returns:
        Dict with 'is_indented', 'indent_level', 'x_position', 'text'
    """
    x0, y0, x1, y1 = line_bbox

    # Check for leading whitespace in text
    stripped_text = line_text.lstrip()
    leading_spaces = len(line_text) - len(stripped_text)

    return {
        'is_indented': leading_spaces > 0 or x0 > 50,  # Adjust threshold as needed
        'indent_level': leading_spaces // 4,  # Assuming 4 spaces per indent
        'x_position': x0,
        'y_position': y0,
        'text': line_text.strip(),
        'original_text': line_text
    }


def extract_lines_and_images_from_pdf(pdf_path: str) -> List[Dict]:
    """
    Extract all lines and images from PDF with their position and indentation info.

    Args:
        pdf_path: Path to the PDF file

    Returns:
        List of dictionaries containing line and image information
    """
    doc = fitz.open(pdf_path)
    all_items = []

    for page_num, page in enumerate(doc):
        # Extract text with position information
        blocks = page.get_text("dict")["blocks"]

        for block in blocks:
            if block["type"] == 0:  # Text block
                for line in block["lines"]:
                    # Get the bounding box of the line
                    bbox = line["bbox"]

                    # Extract text from spans
                    line_text = "".join([span["text"] for span in line["spans"]])

                    if line_text.strip():  # Only process non-empty lines
                        line_info = detect_line_indent(line_text, bbox)
                        line_info['page'] = page_num
                        line_info['bbox'] = bbox
                        line_info['type'] = 'text'
                        all_items.append(line_info)

            elif block["type"] == 1:  # Image block
                bbox = block["bbox"]
                x0, y0, x1, y1 = bbox

                # Check if image is indented (same logic as text)
                image_info = {
                    'type': 'image',
                    'is_indented': x0 > 50,  # Adjust threshold as needed
                    'x_position': x0,
                    'y_position': y0,
                    'page': page_num,
                    'bbox': bbox,
                    'width': x1 - x0,
                    'height': y1 - y0,
                    'text': f"[IMAGE: {x1 - x0:.0f}x{y1 - y0:.0f}px]",
                    'image_index': block.get('number', 0)
                }
                all_items.append(image_info)

    # Sort all items by page and vertical position
    all_items.sort(key=lambda x: (x['page'], x['y_position']))

    doc.close()
    return all_items


def group_notes_by_structure(items: List[Dict], x_threshold: float = 50) -> List[List[Dict]]:
    """
    Group items (text lines and images) into separate notes based on indentation structure.
    A new note starts with a non-indented text line or non-indented image.

    Args:
        items: List of item dictionaries from extract_lines_and_images_from_pdf
        x_threshold: X-position threshold to determine if item is indented

    Returns:
        List of note groups, where each group is a list of items (text/images)
    """
    notes = []
    current_note = []

    for item in items:
        # Check if this is a main item (text or image, not indented)
        if item['type'] == 'text':
            is_main_item = item['x_position'] <= x_threshold and not item['original_text'].startswith((' ', '\t'))
        else:  # image
            is_main_item = item['x_position'] <= x_threshold

        if is_main_item and current_note:
            # Save the previous note and start a new one
            notes.append(current_note)
            current_note = [item]
        else:
            # Add to current note (either first item or indented item)
            current_note.append(item)

    # Don't forget the last note
    if current_note:
        notes.append(current_note)

    return notes


def analyze_pdf_structure(pdf_path: str) -> None:
    """
    Analyze and print the structure of the PDF to help fine-tune thresholds.

    Args:
        pdf_path: Path to the PDF file
    """
    items = extract_lines_and_images_from_pdf(pdf_path)

    print(f"Total items extracted: {len(items)} (text + images)\n")
    print("First 15 items analysis:")
    print("-" * 80)

    for i, item in enumerate(items[:15]):
        if item['type'] == 'text':
            indent_marker = "→ INDENTED" if item['is_indented'] else "MAIN"
            print(f"{i + 1}. [TEXT {indent_marker}] X:{item['x_position']:.1f} | {item['text'][:60]}")
        else:
            indent_marker = "→ INDENTED" if item['is_indented'] else "MAIN"
            print(
                f"{i + 1}. [IMAGE {indent_marker}] X:{item['x_position']:.1f} | Size: {item['width']:.0f}x{item['height']:.0f}px")

    # Find x-position distribution
    x_positions = [item['x_position'] for item in items]
    print(f"\nX-position range: {min(x_positions):.1f} - {max(x_positions):.1f}")

    # Count types
    text_count = sum(1 for item in items if item['type'] == 'text')
    image_count = sum(1 for item in items if item['type'] == 'image')
    print(f"Text lines: {text_count}, Images: {image_count}")

    # Suggest threshold
    main_x = min(x_positions)
    print(f"Suggested x_threshold: {main_x + 10:.1f}")


def save_note_as_pdf(note_items: List[Dict], output_path: str, original_pdf_path: str) -> None:
    """
    Save a single note (including text and images) as a separate PDF file.

    Args:
        note_items: List of item dictionaries (text/images) for this note
        output_path: Path where to save the PDF
        original_pdf_path: Path to original PDF to extract content from
    """
    # Get page range for this note
    pages_needed = sorted(set([item['page'] for item in note_items]))

    # Open original PDF
    src_doc = fitz.open(original_pdf_path)
    new_doc = fitz.open()

    for page_num in pages_needed:
        # Get items on this page
        page_items = [item for item in note_items if item['page'] == page_num]

        if page_items:
            # Find the bounding box that contains all items (text + images) on this page
            page_min_y = min([item['bbox'][1] for item in page_items])
            page_max_y = max([item['bbox'][3] for item in page_items])

            # Get the original page
            src_page = src_doc[page_num]

            # Create crop rectangle with some padding
            crop_rect = fitz.Rect(0, page_min_y - 10, src_page.rect.width, page_max_y + 10)

            # Insert page and crop (this preserves both text and images)
            new_page = new_doc.new_page(width=src_page.rect.width, height=crop_rect.height)
            new_page.show_pdf_page(new_page.rect, src_doc, page_num, clip=crop_rect)

    # Save the new PDF
    new_doc.save(output_path)
    new_doc.close()
    src_doc.close()


def pdf_to_png(pdf_path: str, png_output: str, dpi: int = 300):
    """
    Convert multi-page PDF to a single combined PNG image.
    """
    doc = fitz.open(pdf_path)
    zoom = dpi / 72
    mat = fitz.Matrix(zoom, zoom)

    # Get all page images
    images = []
    total_height = 0
    max_width = 0

    for page in doc:
        pix = page.get_pixmap(matrix=mat)
        images.append(pix)
        total_height += pix.height
        max_width = max(max_width, pix.width)

    # Create combined image using PIL
    from PIL import Image
    import io

    combined = Image.new('RGB', (max_width, total_height))
    y_offset = 0

    for pix in images:
        img = Image.open(io.BytesIO(pix.tobytes()))
        combined.paste(img, (0, y_offset))
        y_offset += pix.height

    combined.save(png_output)
    doc.close()


def process_and_save_all_notes(pdf_path: str, output_folder: str = "output", x_threshold: float = 50) -> None:
    """
    Complete pipeline: extract notes, save as PDFs and PNGs.

    Args:
        pdf_path: Path to the input PDF file
        output_folder: Base output folder (will create pdf/ and images/ subfolders)
        x_threshold: X-position threshold for indent detection
    """
    import os

    # Create output directories
    pdf_folder = os.path.join(output_folder, "pdf")
    images_folder = os.path.join(output_folder, "images")
    os.makedirs(pdf_folder, exist_ok=True)
    os.makedirs(images_folder, exist_ok=True)

    # Extract and group notes
    print("Extracting notes from PDF...")
    lines = extract_lines_and_images_from_pdf(pdf_path)
    notes = group_notes_by_structure(lines, x_threshold=x_threshold)

    print(f"Found {len(notes)} notes. Processing...")

    # Process each note
    for i, note in enumerate(notes, 1):
        note_name = f"note_{i:03d}"
        pdf_output = os.path.join(pdf_folder, f"{note_name}.pdf")
        png_output = os.path.join(images_folder, f"{note_name}.png")

        # Save as PDF
        save_note_as_pdf(note, pdf_output, pdf_path)

        # Convert to PNG
        pdf_to_png(pdf_output, png_output, dpi=300)

        print(f"  ✓ Processed note {i}/{len(notes)}: {note[0]['text'][:50]}...")

    print(f"\n✅ Complete! Saved {len(notes)} notes to:")
    print(f"   PDFs: {pdf_folder}")
    print(f"   PNGs: {images_folder}")


# Example usage:
if __name__ == "__main__":
    pdf_path = "July.pdf"

    # Option 1: Analyze structure first (recommended for first time)
    print("Analyzing PDF structure...")
    analyze_pdf_structure(pdf_path)

    # Option 2: Process and save all notes
    print("\n" + "=" * 80)
    process_and_save_all_notes(pdf_path, output_folder="output", x_threshold=50)
