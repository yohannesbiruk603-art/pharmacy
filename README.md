# 💊 የፋርማሲ አስተዳደር ሲስተም (Pharmacy Management System)

ለኢትዮጵያ ፋርማሲዎች የተሠራ፣ በአማርኛ እና በእንግሊዝኛ የሚሠራ፣ ኢንተርኔት ሳይኖር በኮምፒውተርዎ ላይ የሚሠራ ሲስተም።
Python (Flask) እና SQLite ብቻ ይጠቀማል። ሌላ ዳታቤዝ ሰርቨር አያስፈልግም።

## ምን ያካትታል

| ክፍል | ዝርዝር |
|---|---|
| **የመድኃኒት ክምችት** | ስም፣ ጀነሪክ ስም፣ ዓይነት፣ መጠን፣ አምራች፣ ባርኮድ፣ ዋጋ፤ በባች ቁጥር እና በማብቂያ ቀን መከታተል፤ የክምችት ማነስ እና የማብቂያ ቀን ማስጠንቀቂያዎች |
| **ሽያጭ (POS)** | በስም ወይም በባርኮድ ፈልጎ መሸጥ፤ ቀድሞ ጊዜው የሚያልፈውን ባች መጀመሪያ ይሸጣል (FEFO)፤ ጊዜው ያለፈ መድኃኒት አይሸጥም፤ ደረሰኝ ማተም፤ ጥሬ ገንዘብ / ቴሌብር / ባንክ፤ ቅናሽ፤ ተመላሽ |
| **የሐኪም ማዘዣ** | Rx መድኃኒቶችን መለየት፤ ፋርማሲስት ብቻ ይሸጣቸዋል፤ የሐኪም፣ የታካሚ እና የቀን መረጃ ይመዘገባል |
| **ደንበኞች** | የታካሚ መረጃ፣ የገዟቸው መድኃኒቶች ታሪክ፣ አለርጂ (ሲሸጥ ማስጠንቀቂያ ይሰጣል) |
| **አቅራቢዎች እና ግዢ** | የአቅራቢዎች ዝርዝር፣ የግዢ ትዕዛዝ፣ ዕቃ መረከብ (በራስ-ሰር ወደ ክምችት)፣ ለአቅራቢ ያለ ዕዳ እና ክፍያዎች |
| **ሪፖርቶች** | የቀን/የወር/የዓመት ሽያጭ እና ትርፍ፣ በብዛት የሚሸጡ፣ በክፍያ ዓይነት እና በሻጭ፣ ጊዜው ያለፈ እና የተበላሸ ዕቃ |
| **ተጠቃሚዎች እና ደህንነት** | በይለፍ ቃል መግባት፤ ባለቤት/አስተዳዳሪ፣ ፋርማሲስት፣ ገንዘብ ያዥ፤ የተግባር መዝገብ (audit log)፤ ምትኬ ማውረድ |
| **ተጨማሪ** | አማርኛ/እንግሊዝኛ፤ ኢንተርኔት አያስፈልግም፤ ብዙ ቅርንጫፎች እና በቅርንጫፎች መካከል ክምችት ማስተላለፍ፤ የመድኃኒት መስተጋብር ማስጠንቀቂያ |

## መጫን እና ማስጀመር

### ቀላሉ መንገድ (Windows) — በአንድ ጠቅታ

1. [python.org/downloads](https://www.python.org/downloads/) ላይ Python ይጫኑ። ሲጭኑ **«Add Python to PATH»** የሚለውን ሳጥን ምልክት ያድርጉ።
2. ኮዱን ያውርዱ፦ GitHub ገጹ ላይ አረንጓዴውን **Code** → **Download ZIP**፣ ከዚያ ይክፈቱት (Extract)።
3. በፎልደሩ ውስጥ **`start.bat`**ን ሁለት ጊዜ ይጫኑ። የመጀመሪያ ጊዜ ብቻ ኢንተርኔት ያስፈልጋል፤ ብራውዘር በራሱ ይከፈታል።

(Linux/Mac፦ `./start.sh`)

### እንደ መተግበሪያ መጫን (አዶ እና የራሱ መስኮት)

አፕሊኬሽኑ ሲሠራ በChrome ወይም Edge ውስጥ `http://localhost:5000` ይክፈቱ። በአድራሻ መስመሩ ቀኝ በኩል **«Install»** (ወይም ⊕) አዶ ይታያል፤ ይጫኑት። ከዚያ በዴስክቶፕ ላይ «ፋርማሲ» አዶ ይኖራል፣ እንደ ተራ መተግበሪያ በራሱ መስኮት ይከፈታል። (ሰርቨሩ ማለትም `start.bat` መሠራት አለበት።)

### በእጅ

**የሚያስፈልገው፦** Python 3.10 ወይም ከዚያ በላይ

```bash
# 1. ኮዱን ያውርዱ
git clone https://github.com/yohannesbiruk603-art/pharmacy.git
cd pharmacy

# 2. Flask ይጫኑ (አንድ ጊዜ ብቻ፣ ኢንተርኔት ያስፈልጋል)
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux / macOS
pip install -r requirements.txt

# 3. ያስጀምሩ
flask --app pharmacy run --host 0.0.0.0 --port 5000
```

ከዚያ በብራውዘር **http://localhost:5000** ይክፈቱ። የመጀመሪያው ገጽ የፋርማሲውን ስም እና የባለቤቱን መለያ እንዲፈጥሩ ይጠይቃል።

በአንድ ፋርማሲ ውስጥ ያሉ ሌሎች ኮምፒውተሮች ወይም ስልኮች (በተመሳሳይ Wi-Fi/ኔትወርክ) `http://<የዋናው-ኮምፒውተር-IP>:5000` በመክፈት መጠቀም ይችላሉ።

### ለዕለት ተዕለት ሥራ (production)

`flask run` ለሙከራ ነው። ለቋሚ ሥራ የተሻለ ሰርቨር ይጠቀሙ፦

```bash
pip install waitress
waitress-serve --host 0.0.0.0 --port 5000 --call pharmacy:create_app
```

## ምትኬ (Backup)

- **ከፕሮግራሙ ውስጥ፦** አስተዳደር → ምትኬ → «ምትኬ አውርድ»
- **ከትዕዛዝ መስመር፦** `flask --app pharmacy backup backups` (ቀን የተጻፈበት ፋይል `backups/` ውስጥ ያስቀምጣል)
- **መመለስ፦** ፕሮግራሙን ያቁሙ፣ ምትኬውን `instance/pharmacy.db` በሚለው ስም ይተኩ፣ እንደገና ያስጀምሩ።

ሁሉም መረጃ በ`instance/pharmacy.db` ፋይል ውስጥ ነው። በየቀኑ ምትኬ ወስደው በሌላ ቦታ (ፍላሽ፣ ክላውድ) ያስቀምጡ።

## የሥራ ድርሻዎች

| ድርሻ | ምን ማድረግ ይችላል |
|---|---|
| ባለቤት/አስተዳዳሪ | ሁሉንም፦ ተጠቃሚዎች፣ ቅርንጫፎች፣ ቅንብሮች፣ ምትኬ፣ ለአቅራቢ ክፍያ፣ ክምችት ማስተላለፍ |
| ፋርማሲስት | ክምችት፣ ግዢ፣ Rx መድኃኒቶችን መሸጥ፣ የደህንነት ማስጠንቀቂያ ማለፍ፣ ተመላሽ፣ ሪፖርቶች |
| ገንዘብ ያዥ | ያለ ማዘዣ የሚሸጡ መድኃኒቶችን መሸጥ እና ደንበኛ መመዝገብ ብቻ (የራሱን ሽያጮች ብቻ ያያል) |

## ማስታወሻዎች

- **የመድኃኒት መስተጋብር ዝርዝር፦** ለምሳሌ ያህል ጥቂት የታወቁ መስተጋብሮች (warfarin + aspirin፣ ወዘተ) ተካትተዋል። ሙሉ ዝርዝር አይደለም — ፋርማሲስት በ«የመድኃኒት መስተጋብር» ገጽ ማረጋገጥ እና ማሟላት አለበት። ሲስተሙ የፋርማሲስቱን ሙያዊ ውሳኔ አይተካም።
- **ሕጋዊ መስፈርቶች፦** የEFDA (የኢትዮጵያ ምግብና መድኃኒት ባለሥልጣን) እና የገቢዎች ሚኒስቴር (ደረሰኝ/ፊስካል ማሽን) መስፈርቶችን ያረጋግጡ። ይህ ሲስተም የተመዘገበ የፊስካል ማሽን አይደለም።
- **ሚስጥራዊ ቁልፍ፦** በመጀመሪያ ሲነሳ `instance/secret_key` በራስ-ሰር ይፈጠራል። ከፈለጉ `PHARMACY_SECRET_KEY` በሚለው environment variable መስጠት ይችላሉ።

## ለገንቢዎች (Developers)

```
pharmacy/
  __init__.py     app factory, CSRF, template helpers
  db.py           SQLite helpers, init-db & backup commands
  schema.sql      all tables
  auth.py         setup, login, roles
  inventory.py    medicines, batches, write-offs, transfers, alerts
  sales.py        POS, FEFO stock allocation, Rx & safety checks, receipts, returns
  people.py       customers, prescriptions
  purchases.py    suppliers, purchase orders, supplier payments
  reports.py      dashboard, sales/profit and losses reports
  admin.py        users, branches, settings, audit log, backup, interactions
  i18n.py         Amharic / English text
  templates/      Jinja pages
  static/         CSS (no external CDNs — works offline)
tests/            pytest suite
```

Run the tests: `pip install pytest && python -m pytest`
