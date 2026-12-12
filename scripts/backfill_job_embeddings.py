from sqlalchemy import text

from app.database.connection import engine
from app.services.embedding_service import embed


def job_text(row):
    skills = row["skills_required"] or []

    return " ".join([
        f"Job title: {row['title']}",
        f"Description: {row['description']}",
        f"District: {row['district']}",
        f"Required skills: {', '.join(skills)}",
        f"Job type: {row['job_type'] or 'Not specified'}",
    ])


def main():
    with engine.connect() as c:
        rows = c.execute(
            text("""
                SELECT job_id, title, description, district,
                       skills_required, job_type
                FROM jobs
                WHERE embedding IS NULL
                ORDER BY job_id
            """)
        ).mappings().all()

    print(f"Jobs needing embeddings: {len(rows)}")

    for row in rows:
        vector = embed(job_text(row))
        vector_string = "[" + ",".join(map(str, vector)) + "]"

        with engine.begin() as c:
            c.execute(
                text("""
                    UPDATE jobs
                    SET embedding = CAST(:emb AS vector)
                    WHERE job_id = :j AND embedding IS NULL
                """),
                {"emb": vector_string, "j": row["job_id"]},
            )

        print(f"Embedded job {row['job_id']}: {row['title']}")

    print("Backfill complete.")


if __name__ == "__main__":
    main()
