from flask import Flask, request, jsonify
import requests
from requests.auth import HTTPBasicAuth
from flask_cors import CORS
from datetime import datetime
import base64
import os
import random

app = Flask(__name__)
CORS(app)

# Pull keys from Render and remove any hidden spaces
CONSUMER_KEY = os.environ.get("CONSUMER_KEY", "").strip()
CONSUMER_SECRET = os.environ.get("CONSUMER_SECRET", "").strip()
PASSKEY = os.environ.get("PASSKEY", "").strip()
BUSINESS_SHORT_CODE = "174379"

verified_checkout_payments = {}

def get_safaricom_token():

    token_url = "https://" + "sandbox." + "safaricom.co.ke" + "/oauth/v1/generate?grant_type=client_credentials"

    try:
        response = requests.get(token_url, auth=HTTPBasicAuth(CONSUMER_KEY, CONSUMER_SECRET), timeout=15)
        if response.status_code == 200:
            return response.json().get('access_token'), None
        else:
            return None, f"Safaricom HTTP {response.status_code}: {response.text}"
    except Exception as e:
        return None, f"Connection Error: {str(e)}"

@app.route('/stkpush', methods=['POST'])
def initiate_live_stk():
    try:
        payload = request.get_json()
        raw_phone = payload.get('phone', '').strip()
        amount = payload.get('amount', 50)

        formatted_phone = "254" + raw_phone[1:] if raw_phone.startswith('0') else raw_phone

        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        password_source = BUSINESS_SHORT_CODE + PASSKEY + timestamp
        encoded_password = base64.b64encode(password_source.encode()).decode('utf-8')

        access_token, token_error = get_safaricom_token()
        if not access_token:
            return jsonify({"status": "Error", "message": f"Handshake failed -> {token_error}"}), 500

        stk_url = "https://" + "sandbox." + "safaricom.co.ke" + "/mpesa/stkpush/v1/processrequest"

        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        }

        checkout_request_id = f"REV{random.randint(10000, 99999)}"
        verified_checkout_payments[checkout_request_id] = False
        callback_endpoint = os.environ.get("MPESA_CALLBACK_URL", "https://onrender.com").strip()

        stk_payload = {
            "BusinessShortCode": BUSINESS_SHORT_CODE,
            "Password": encoded_password,
            "Timestamp": timestamp,
            "TransactionType": "CustomerPayBillOnline",
            "Amount": int(amount),
            "PartyA": formatted_phone,
            "PartyB": BUSINESS_SHORT_CODE,
            "PhoneNumber": formatted_phone,
            "CallBackURL": callback_endpoint,
            "AccountReference": checkout_request_id,
            "TransactionDesc": "RevisionMaterials"
        }

        safaricom_response = requests.post(stk_url, json=stk_payload, headers=headers)
        response_data = safaricom_response.json()

        if response_data.get("ResponseCode") == "0":
            return jsonify({
                "status": "Success",
                "checkout_id": checkout_request_id,
                "message": "STK Push dispatched! Check your handset screen."
            }), 200
        else:
            return jsonify({
                "status": "Failed",
                "message": response_data.get("ResponseDescription", "Safaricom rejected parameters.")
            }), 400

    except Exception as err:
        return jsonify({"status": "Error", "message": str(err)}), 500

@app.route('/mpesa-callback', methods=['POST'])
def mpesa_callback_listener():
    callback_data = request.get_json()
    try:
        stk_callback = callback_data['Body']['stkCallback']
        if stk_callback['ResultCode'] == 0:
            meta_items = stk_callback.get('CallbackMetadata', {}).get('Item', [])
            for item in meta_items:
                if item.get('Name') == 'AccountReference':
                    verified_checkout_payments[item.get('Value')] = True
    except Exception as e:
        print(f"Callback error: {e}")
    return jsonify({"ResultCode": 0, "ResultDesc": "Confirmation Accepted"}), 200

@app.route('/check-payment/<checkout_id>', methods=['GET'])
def check_payment_status(checkout_id):
    return jsonify({"verified": verified_checkout_payments.get(checkout_id, False)}), 200

if __name__ == '__main__':
    app.run(debug=True, port=5000)
