-- liquibase formatted sql

-- changeset centos:1784844198382-1 splitStatements:false
ALTER TABLE TEST1 DROP PRIMARY KEY;

-- changeset centos:1784844198382-2 splitStatements:false
ALTER TABLE TEST1 ADD CONSTRAINT "SYS_CONSTRAINT_5dc386e2-023c-4d92-96bc-7acd9946b3da" PRIMARY KEY (ID) NORELY;

