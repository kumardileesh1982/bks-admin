"""The Excel format for uploads: one file with a sheet for each kind. The headings are the ones the import knows by itself."""
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .importer import BLOOD

SHEETS = {"members": "Members", "family": "Family", "payments": "Old payments", "receipts": "Account receipts", "books": "Library books", "loans": "Library transactions"}
WHERE = {"members": "Admin > Import > Members", "family": "Admin > Import > Spouses and children", "payments": "Admin > Import > Old payments and invoice dates",
         "receipts": "Admin > Import > Account receipts", "books": "Admin > Import > Library books", "loans": "Admin > Import > Library transactions"}
WHAT = {"members": "One row for each main member.", "family": "One row for each spouse or child. Upload after Members.",
        "payments": "Membership payments made in the old software. For information only: they are not counted in the accounts here.",
        "receipts": "Receipts that are not membership, such as donation, hall rent or sponsorship. They ARE counted in the accounts and the Tally export.",
        "books": "One row for each copy of a book.", "loans": "One row for each book that was issued. Upload after Members and Library books."}
METHODS = ["Cash", "BenefitPay", "Card", "Bank transfer", "Cheque"]
DAY, TEXT = "day/month/year", "text"
BOOKS = {"barcode": "Barcode", "book no": "Book No", "name": "Name", "author": "Author", "category": "Category", "publisher": "Publisher", "state": "State"}
# field: (how to write it, example). Fields that are not here are plain text.
NOTE = {
    "members": {"member_number": ("The BKS member number. It must not repeat", "10240"), "title": ("Mr, Mrs, Ms or Dr", "Mr"), "name": ("Full name", "Sample Name"), "cpr": ("9 digits, also the zero in front", "012345678"),
                "old_member_number": ("The number in the old software, if it was different", "D240"), "date_joined": (DAY, "15/01/2020"), "date_of_birth": (DAY, "20/05/1985"), "blood_group": ("Choose from the list", "O+"), "education": (TEXT, "Degree"),
                "mobile": ("8 digits for Bahrain. For other countries start with the country code", "39000000"), "whatsapp": ("The same as mobile", "39000000"), "phone": ("Other phone", "17000000"), "email": (TEXT, "name@example.com"),
                "address_bahrain": ("Flat, building, road, block, area", "Flat 1, Bldg 10, Road 100, Block 300, Manama"), "address_india": (TEXT, "House name, place, PIN"), "kerala_district": (TEXT, "Thrissur"), "profession": (TEXT, "Accounts"),
                "designation": (TEXT, "Manager"), "company_name": (TEXT, "Sample Trading"), "proposed_by": (TEXT, "Proposer Name"), "seconded_by": (TEXT, "Seconder Name"), "proposed_no": (TEXT, "10010"), "seconded_no": (TEXT, "10020"), "date_of_wedding": (DAY, "14/05/2010"),
                "interests": ("With commas", "Music, Drama"), "other_clubs": (TEXT, "Sample Club"), "emergency_bahrain": ("Name and number", "Friend Name 39000001"), "emergency_india": ("Name and number", "Relative Name 919000000000"),
                "vehicles": ("Number plates with commas", "123456, 234567"), "paid_till": ("The LAST DAY that is paid. The dues start from the next day", "31/12/2026")},
    "family": {"family_number": ("Leave empty: the system gives it. The spouse ends with 1, the children 2 to 9, the oldest first", "10241"), "member_number": ("The number of the main member. Repeat it in every row", "10240"), "old_member_number": ("Only if the member number is not known", ""), "member_cpr": ("Only if the member number is not known", ""),
               "relation": ("Spouse, Son or Daughter", "Spouse"), "name": ("Full name", "Sample Spouse"), "dob": (DAY + ". Needed for a child's entry card", "10/02/1990"), "cpr": ("9 digits, if in Bahrain", "012345679"), "mobile": (TEXT, "39000002"), "whatsapp": (TEXT, "39000002"),
               "email": (TEXT, "spouse@example.com"), "blood": ("Choose from the list", "A+"), "education": (TEXT, "Degree"), "profession": (TEXT, "Teacher"), "designation": (TEXT, ""), "company_name": ("If working", "Sample School"), "school": ("For children", ""), "interests": ("With commas", "Dance")},
    "payments": {"member_number": ("Member number", "10240"), "old_member_number": ("Only if the member number is not known", ""), "member_cpr": ("Only if the member number is not known", ""), "number": ("The number in the old software", "INV/2026/0101"), "invoice_date": (DAY, "01/03/2026"),
                 "paid_on": (DAY, "05/03/2026"), "amount": ("BD, with three digits after the point", "33.000"), "method": (TEXT, "Cash"), "about": (TEXT, "Membership one year"), "paid_till": ("The last day paid by this payment. The latest one also sets the member's date", "28/02/2027")},
    "receipts": {"number": ("The number of the old receipt. It must not repeat, and must not start with BKS-. A / is saved as -", "R-0451"), "paid_on": (DAY, "12/03/2026"), "name": ("Company, organisation or person", "Sample Trading"), "member_number": ("Only if the payer is a member", ""),
                 "ledger": ("Exactly as in Ledgers and banks", "Donation"), "about": ("What it is for", "Onam sponsorship"), "amount": ("BD, with the VAT inside", "110.000"), "vat": ("0 or 10. Empty means no VAT", "10"), "method": ("Choose from the list", "Cheque"),
                 "bank": ("Exactly as in Ledgers and banks. Empty for cash", "Sample Bank Account"), "reference": ("Cheque or transfer number", "004512")},
    "books": {"barcode": ("The number under the barcode. It must not repeat", "000123"), "book no": ("Shelf number", "N-45"), "name": ("Name of the book", "Sample Book"), "author": (TEXT, "Sample Author"), "category": (TEXT, "Novel"), "publisher": (TEXT, "Sample Books"),
              "state": ("Write Issued only when the book is out and you do not know with whom", "")},
    "loans": {"barcode": ("Barcode of the book", "000123"), "book_no": ("Only if the barcode is not known", ""), "member_number": ("Who took the book", "10240"), "old_member_number": ("Only if the member number is not known", ""), "member_cpr": ("Only if the member number is not known", ""),
              "guest_mobile": ("For a library guest: the mobile saved in Library > Guests", ""), "issued_on": (DAY, "01/12/2026"), "due_on": (DAY + ". Empty means the normal library days", "15/12/2026"), "returned_on": (DAY + ". Empty means the book is still out", "")},
}
SKIP = {"spouse", "children", "associate_member"}  # the Family sheet is clearer
FONT = "Arial"


def workbook(kinds: dict) -> bytes:
    wb = Workbook()
    start = wb.active
    start.title = "Start here"
    head, line = PatternFill("solid", fgColor="143F3B"), Side(style="thin", color="C9D1CD")
    need, white, box = PatternFill("solid", fgColor="FFF2B3"), Font(name=FONT, bold=True, color="FFFFFF"), Border(bottom=line)
    rows = [("BKS upload format", True), ("1. Fill the sheets you need. Start from row 2 and do not change the headings in row 1.", False), ("2. A yellow heading is needed. The others can stay empty.", False),
            ("3. Write dates as day/month/year, such as 31/12/2026. Keep the zero in front of a CPR.", False), ("4. Upload this file once in Import and export. The system reads every filled sheet by itself, in the order below.", False),
            ("5. Always press Show a preview first. Nothing is saved before you press Save.", False), ("6. This file holds personal details. Keep it safe and send it only to the BKS office.", False)]
    for i, (text, big) in enumerate(rows, start=1):
        start.cell(i, 1, text).font = Font(name=FONT, bold=big, size=16 if big else 11)
    for c, t in enumerate(("Sheet", "Upload it in", "What goes in it"), start=1):
        x = start.cell(9, c, t)
        x.font, x.fill = white, head
    guide = wb.create_sheet("Guide with examples")
    guide.append(["Sheet", "Column", "Needed", "How to write it", "Example"])
    for i, (k, title) in enumerate(SHEETS.items(), start=10):
        for c, t in enumerate((title, WHERE[k], WHAT[k]), start=1):
            x = start.cell(i, c, t)
            x.font, x.alignment, x.border = Font(name=FONT, bold=c == 1), Alignment(wrap_text=True, vertical="top"), box
        fields, required = (BOOKS, ["barcode", "name"]) if k == "books" else kinds[k][1:3]
        required = [*required, *{"members": ["name", "paid_till"], "family": ["member_number", "relation"], "payments": ["member_number"], "loans": ["barcode", "member_number", "issued_on"]}.get(k, [])]
        ws = wb.create_sheet(title)
        ws.freeze_panes = "B2" if k != "members" else "C2"
        ws.row_dimensions[1].height = 44
        n = 0
        for f, label in fields.items():
            if f in SKIP or k == "members" and f.startswith(("spouse_", "child")):
                continue
            n += 1
            how, example = NOTE[k].get(f, (TEXT, ""))
            x, letter = ws.cell(1, n, label), get_column_letter(n)
            x.font = Font(name=FONT, bold=True, color="000000" if f in required else "FFFFFF")
            x.fill, x.alignment = need if f in required else head, Alignment(wrap_text=True, vertical="center")
            col = ws.column_dimensions[letter]
            col.width = max(14, min(34, len(label) + 4, 34))
            col.font = Font(name=FONT)
            col.number_format = "dd/mm/yyyy" if how.startswith((DAY, "The LAST DAY", "The last day")) else "0.000" if f == "amount" else "0" if f == "vat" else "@"  # text keeps the zeros in front
            choices = {"blood_group": BLOOD, "blood": BLOOD, "relation": ["Spouse", "Son", "Daughter"], "vat": ["0", "10"], "title": ["Mr", "Mrs", "Ms", "Dr"], "state": ["Issued"]}.get(f) or (METHODS if f == "method" and k == "receipts" else None)
            if choices:
                dv = DataValidation(type="list", formula1='"' + ",".join(choices) + '"', allow_blank=True, showErrorMessage=True, errorTitle="Choose from the list", error="Choose a value from the list")
                ws.add_data_validation(dv)
                dv.add(f"{letter}2:{letter}10000")
            guide.append([title, label, "Yes" if f in required else "", how[0].upper() + how[1:], example])
    for r in guide.iter_rows():
        for x in r:
            x.font, x.alignment, x.border = Font(name=FONT, bold=x.column <= 2), Alignment(wrap_text=True, vertical="top"), box
            x.number_format = "@"
    for x in guide[1]:
        x.font, x.fill = white, head
    guide.freeze_panes, guide.auto_filter.ref = "C2", guide.dimensions
    for ws, sizes in ((start, (24, 46, 90)), (guide, (22, 34, 10, 62, 44))):
        for i, w in enumerate(sizes, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight, ws.sheet_properties.pageSetUpPr.fitToPage = "landscape", 1, 0, True
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def own_sheets(raw: bytes) -> list[str]:
    """The kinds that have their own sheet in this file: our format, also after saving it in another program."""
    try:
        names = [n.strip().lower() for n in load_workbook(BytesIO(raw), read_only=True).sheetnames]
    except Exception:
        return []
    return [k for k, title in SHEETS.items() if any(n.startswith(title.lower()) for n in names)]


def pick(wb, kind: str):
    """The sheet of this kind in our own format, or the open sheet of any other file."""
    title = SHEETS[kind].lower()
    names = {n.strip().lower(): n for n in wb.sheetnames}
    if title in names:
        return wb[names[title]]
    near = [n for k, n in names.items() if k.startswith(title)]  # Numbers on a Mac writes "Members - Table 1"
    return wb[near[0]] if near else wb.active
