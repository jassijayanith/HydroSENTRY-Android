import main

main.initialize_database()
main.initialize_dmc_database()

print("Database initialization: PASSED")

result = main.sync_dmc_official_warnings()

print("\nDMC SOURCE:", result["source"])
print("DOCUMENTS CHECKED:", result["checked_this_sync"])
print("DOCUMENTS SAVED:", len(result["warnings"]))
print("SYNC TIME:", result["synced_at"])

for item in result["warnings"][:10]:
    print(
        item["document_status"],
        "| HTTP:", item["http_status"],
        "|", item["title"][:150]
    )

print("\nDMC SYNCHRONISATION COMPLETED")
