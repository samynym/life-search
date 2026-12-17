# Replace all WhatsApp chunks so voice-note transcripts land inside their chats.
import sync, turbopuffer
ns = turbopuffer.Turbopuffer(region="gcp-us-central1").namespace(sync.NS)
rows = sync.whatsapp(0)
ns.write(delete_by_filter=("source", "Eq", "whatsapp"))
print("whatsapp chunks", len(rows), "upserted", sync.push(ns, rows), flush=True)
