create or replace view VIEW_CHECK_VW(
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
