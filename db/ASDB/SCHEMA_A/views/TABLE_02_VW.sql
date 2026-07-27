create or replace view TABLE_02_VW(
	ID,
	NAME,
	TOGGLE,
	DATE
) as 
SELECT
	id,
	name, 
	toggle, 
	date 
FROM table_02;
