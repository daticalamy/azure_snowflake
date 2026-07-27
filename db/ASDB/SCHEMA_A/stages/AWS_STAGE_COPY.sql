-- Reconstructed from SHOW STAGES + DESCRIBE STAGE (GET_DDL does not support STAGE objects).
-- Review before use: storage credentials are never exposed by Snowflake and are omitted below.
CREATE OR REPLACE STAGE "ASDB"."SCHEMA_A"."AWS_STAGE_COPY"
  URL = 's3://snowflakebucket-copyoption/size/'
  FILE_FORMAT = (TYPE = CSV);
