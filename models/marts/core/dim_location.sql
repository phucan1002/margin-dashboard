-- Grain: one row per fulfilment location, named exactly as in the Xero tracking category.
-- Fixed list: the two warehouses plus Amazon FBA (Amazon's own fulfilment network).

select cast('Melbourne'  as {{ dbt.type_string() }}) as location, cast('Warehouse'   as {{ dbt.type_string() }}) as location_type
union all
select cast('Brisbane'   as {{ dbt.type_string() }}),             cast('Warehouse'   as {{ dbt.type_string() }})
union all
select cast('Amazon FBA' as {{ dbt.type_string() }}),             cast('Marketplace' as {{ dbt.type_string() }})
