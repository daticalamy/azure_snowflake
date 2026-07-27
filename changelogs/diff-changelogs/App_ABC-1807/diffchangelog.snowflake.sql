-- liquibase formatted sql

-- changeset centos:1785168794047-2 splitStatements:false
ALTER TABLE TABLE_02 ADD COLUMN COL_03 VARCHAR(5);

-- changeset centos:1785168794047-1 splitStatements:false
CREATE OR REPLACE PROCEDURE "HELLO_WORLD"()
RETURNS VARCHAR
LANGUAGE SQL
EXECUTE AS OWNER
AS '
BEGIN
    RETURN ''Hello World! Version 7'';
END;
';

