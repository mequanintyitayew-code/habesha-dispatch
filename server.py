import os
import json
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, send_from_directory, request, jsonify

app = Flask(__name__, static_folder='.')
DATABASE_URL = os.environ.get("DATABASE_URL")

def get_db_connection():
    conn = psycopg2.connect(DATABASE_URL)
    return conn

def init_db():
    if not DATABASE_URL:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS dispatch (
            id SERIAL PRIMARY KEY,
            company TEXT,
            transportType TEXT,
            fdc TEXT UNIQUE,
            date TEXT,
            plate TEXT,
            destin TEXT,
            orig TEXT,
            dealer TEXT,
            product TEXT,
            litter DOUBLE PRECISION,
            rate DOUBLE PRECISION,
            transAmt DOUBLE PRECISION
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS pending_queues (
            queue_key TEXT PRIMARY KEY,
            items_json TEXT,
            is_approved1 INTEGER DEFAULT 0,
            is_approved2 INTEGER DEFAULT 0,
            comment1_text TEXT DEFAULT '',
            comment2_text TEXT DEFAULT ''
        )
    ''')
    conn.commit()
    cursor.close()
    conn.close()

# Gunicorn በ Render ላይ ሲያስነሳው ዳታቤዙ እና ሠንጠረዦቹ መኖራቸውን ያረጋግጣል
init_db()

@app.route('/')
def index():
    return send_from_directory('.', 'borkena.html')

@app.route('/api/records', methods=['GET'])
def get_records():
    conn = get_db_connection()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    cursor.execute("SELECT * FROM dispatch ORDER BY id ASC")
    rows = []
    for row in cursor.fetchall():
        item = dict(row)
        # PostgreSQL column names በትንሽ ፊደል ስለሚመለሱ ከ borkena.html ጋር እንዲጣጣሙ
        item['transportType'] = item.pop('transporttype', '')
        item['transAmt'] = item.pop('transamt', 0)
        rows.append(item)
    cursor.close()
    conn.close()
    return jsonify(rows)

@app.route('/api/check_fdc/<fdc_val>', methods=['GET'])
def check_fdc(fdc_val):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM dispatch WHERE fdc = %s", (fdc_val,))
    exists = cursor.fetchone() is not None
    cursor.close()
    conn.close()
    return jsonify({"exists": exists})

@app.route('/api/queue', methods=['GET', 'POST'])
def handle_pending_queue():
    conn = get_db_connection()
    cursor = conn.cursor(cursor_factory=RealDictCursor)

    if request.method == 'GET':
        company = request.args.get('company', '')
        transport = request.args.get('transportType', '')
        key = f"{company}__{transport}"
        cursor.execute("SELECT * FROM pending_queues WHERE queue_key = %s", (key,))
        row = cursor.fetchone()
        cursor.close()
        conn.close()

        if not row:
            return jsonify({
                "items": [],
                "isApproved1": False,
                "isApproved2": False,
                "comment1Text": "",
                "comment2Text": ""
            })

        try:
            items = json.loads(row['items_json'] or '[]')
        except Exception:
            items = []

        return jsonify({
            "items": items,
            "isApproved1": bool(row['is_approved1']),
            "isApproved2": bool(row['is_approved2']),
            "comment1Text": row['comment1_text'] or "",
            "comment2Text": row['comment2_text'] or ""
        })

    payload = request.get_json(silent=True) or {}
    company = payload.get('company', '')
    transport = payload.get('transportType', '')
    key = f"{company}__{transport}"
    items_json = json.dumps(payload.get('items', []), ensure_ascii=False)
    is_app1 = 1 if payload.get('isApproved1') else 0
    is_app2 = 1 if payload.get('isApproved2') else 0
    c1 = payload.get('comment1Text', '')
    c2 = payload.get('comment2Text', '')

    cursor.execute('''
        INSERT INTO pending_queues (queue_key, items_json, is_approved1, is_approved2, comment1_text, comment2_text)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT(queue_key) DO UPDATE SET
            items_json = EXCLUDED.items_json,
            is_approved1 = EXCLUDED.is_approved1,
            is_approved2 = EXCLUDED.is_approved2,
            comment1_text = EXCLUDED.comment1_text,
            comment2_text = EXCLUDED.comment2_text
    ''', (key, items_json, is_app1, is_app2, c1, c2))
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({"status": "success"})

@app.route('/api/save_batch', methods=['POST'])
def save_batch():
    try:
        entries = request.get_json()
        conn = get_db_connection()
        cursor = conn.cursor()
        
        for entry in entries:
            fdc_val = entry.get('fdc')
            cursor.execute("SELECT id FROM dispatch WHERE fdc = %s", (fdc_val,))
            if cursor.fetchone():
                continue
            
            cursor.execute('''
                INSERT INTO dispatch (company, transportType, fdc, date, plate, destin, orig, dealer, product, litter, rate, transAmt)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ''', (
                entry.get('company'), entry.get('transportType'), fdc_val,
                entry.get('date'), entry.get('plate'), entry.get('destin'),
                entry.get('orig'), entry.get('dealer'), entry.get('product'),
                entry.get('litter'), entry.get('rate'), entry.get('transAmt')
            ))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

@app.route('/api/delete_record/<int:record_id>', methods=['DELETE'])
def delete_record(record_id):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM dispatch WHERE id = %s", (record_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

if __name__ == '__main__':
    init_db()
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)
