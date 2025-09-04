from google import genai
from google.genai import types
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from dotenv import load_dotenv
import os
import fitz  # PyMuPDF
import traceback
import io
import json
import re

load_dotenv()

# Initialize Gemini client
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": [
    "http://localhost:3000",
    "https://internship-experiment-frontend.vercel.app"
]}})

def parse_editing_instructions(prompt):
    """
    Parse user instructions with Gemini.
    Supports both {instructions: [...]} schema and {original, modified} format.
    """
    print(f"[DEBUG] ===== PARSING EDITING INSTRUCTIONS =====")
    print(f"[DEBUG] User prompt: '{prompt}'")

    try:
        response = client.models.generate_content(
            model="gemini-2.0-flash-exp",
            contents=f"User instruction: {prompt}",
            config=types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json"
            )
        )

        raw = response.text.strip()
        print(f"[DEBUG] Raw JSON response: {raw}")

        data = json.loads(raw)

        # CASE 1: Schema with instructions
        if "instructions" in data:
            return data["instructions"]

        # CASE 2: Gemini returned full original+modified
        if "original" in data and "modified" in data:
            return [{
                "type": "replace",
                "target": data["original"],
                "replacement": data["modified"]
            }]

        return []

    except Exception as e:
        print(f"[ERROR] Failed to parse instructions: {e}")
        traceback.print_exc()

        # Fallback: regex-based "change X to Y"
        if 'change "' in prompt.lower() and '" to "' in prompt.lower():
            match = re.search(r'change\s*["\']([^"\']+)["\']\s*to\s*["\']([^"\']+)["\']', prompt, re.IGNORECASE)
            if match:
                return [{
                    "type": "replace",
                    "target": match.group(1),
                    "replacement": match.group(2)
                }]
        return []

def apply_instructions_in_place(doc, instructions):
    """
    Apply instructions directly to PDF pages in place (keeps layout).
    Uses redaction+replacement to overwrite text.
    """
    print(f"[DEBUG] ===== APPLYING INSTRUCTIONS TO PDF =====")
    applied_changes = []

    for i, inst in enumerate(instructions):
        itype = inst.get("type")
        target = inst.get("target")
        replacement = inst.get("replacement")

        if itype == "replace" and target and replacement:
            print(f"[DEBUG] Instruction {i+1}: Replace '{target}' -> '{replacement}'")

            for page_num in range(len(doc)):
                page = doc[page_num]
                matches = page.search_for(target)

                if not matches:
                    continue

                for rect in matches:
                    # Mark text for redaction
                    page.add_redact_annot(rect, text=replacement)
                page.apply_redactions()
                applied_changes.append(f"Replaced '{target}' with '{replacement}' on page {page_num+1}")

        else:
            print(f"[WARNING] Skipping unsupported instruction: {inst}")

    return applied_changes

@app.route("/api/edit-pdf", methods=["POST"])
def edit_pdf():
    try:
        print(f"\n[DEBUG] ===== NEW PDF EDIT REQUEST =====")

        if "file" not in request.files:
            return jsonify({"error": "No PDF uploaded"}), 400

        pdf_file = request.files["file"]
        prompt = request.form.get("prompt", "")

        if not prompt.strip():
            return jsonify({"error": "No editing prompt provided"}), 400

        file_bytes = pdf_file.read()
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        print(f"[DEBUG] PDF opened successfully. Pages: {len(doc)}")

        if len(doc) == 0:
            return jsonify({"error": "PDF has no pages"}), 400

        # Parse editing instructions
        instructions = parse_editing_instructions(prompt)
        if not instructions:
            return jsonify({"error": "Could not understand editing instructions"}), 400

        # Apply instructions
        applied_changes = apply_instructions_in_place(doc, instructions)

        # Export modified PDF
        pdf_bytes = doc.tobytes()
        doc.close()

        if not applied_changes:
            print("[WARNING] No changes applied to PDF.")

        return send_file(
            io.BytesIO(pdf_bytes),
            as_attachment=True,
            download_name="edited.pdf",
            mimetype="application/pdf",
        )

    except Exception as e:
        print(f"[FATAL ERROR] {e}")
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500

if __name__ == "__main__":
    print("[DEBUG] Starting Flask server...")
    print(f"[DEBUG] Gemini API key configured: {bool(os.getenv('GEMINI_API_KEY'))}")
    app.run(debug=True, host="0.0.0.0", port=5000)
