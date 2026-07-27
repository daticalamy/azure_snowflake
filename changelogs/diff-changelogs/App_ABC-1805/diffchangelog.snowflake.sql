-- liquibase formatted sql

-- changeset centos:1785162696543-2 splitStatements:false
ALTER TABLE TABLE_02 ADD COLUMN COL_02 VARCHAR(5);

-- changeset centos:1785162696543-1 splitStatements:false
CREATE OR REPLACE PROCEDURE "HELLO_WORLD"()
RETURNS VARCHAR
LANGUAGE SQL
EXECUTE AS OWNER
AS '
BEGIN
    RETURN ''Hello World! Version 6'';
END;
';

