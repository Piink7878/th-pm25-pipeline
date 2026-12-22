select
    s.station_id,
    a.province,
    s.station_type,
    coalesce(s.station_type = 'MOBILE', false) as is_mobile,
    s.name_th,
    s.name_en
from {{ source('ref', 'station') }} as s
left join {{ ref('province_alias') }} as a
    on a.label_key = lower(trim(regexp_replace(s.province_label, '\s+', ' ', 'g')))
