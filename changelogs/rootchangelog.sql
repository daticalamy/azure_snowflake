--liquibase formatted sql

--includeAll path:diff-changelogs/ errorIfMissingOrEmpty:false relativeToChangelogFile:true

--changeset asmith:1
create table test1 (  
    id int primary key,
    name varchar(255)  
);  
--rollback drop table test1; 