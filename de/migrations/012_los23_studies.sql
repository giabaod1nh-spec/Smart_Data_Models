CREATE TABLE IF NOT EXISTS smart_traffic.gold_los23_studies_v1
(
    study_id FixedString(64),
    published_at DateTime64(3, 'UTC') DEFAULT now64(3),
    payload String
)
ENGINE = ReplacingMergeTree(published_at)
ORDER BY study_id;
