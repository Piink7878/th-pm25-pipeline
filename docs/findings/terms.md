# Terms-of-use review for the public app (Part 5, Task 1)

Reviewed 2026-12-24 by reading the public pages below. Quotes are short; the full texts are at the URLs. This is a record of what was found, not legal advice.

## What was read

| Source | What it says about reuse | URL |
|---|---|---|
| DGA Open Government License, Terms and Conditions v1.0 (10 June 2021), the licence that applies to datasets published on data.go.th | The user "can copy, publish, distribute or benefitially process the Data in whatever methods" for service and innovation purposes; may combine it with other data (education, analysis, research, services); may apply it "by any means or methods, of which do not change substantive definitions to be misled from the originals". **No fee, no restriction to non-commercial use, no territory or period limit.** The user "shall state references for the Use of Data, at all the time", naming the source and the owning organisation, and where the producer cannot be identified, the sentence "The right to Use the Data is subject to the terms and conditions for DGA Open Government License". Exceptions: legally prohibited data, logos and government emblems, military insignia, third-party intellectual property rights. No warranty; DGA is not liable for accuracy. | https://data.go.th/pages/dga-open-government-license (the English PDF linked there) |
| data.go.th "Conditions for Use of Open Government Data Platform" (2021) | Point to the DGA licence for datasets ("The User can access to use Data ... under ... the terms and conditions of DGA Open Government License"). The only rate limit is for the data.go.th API: 1,000 requests per user per day with an API key. | https://data.go.th/uploads/page_images/2021-04-30-061647.317473Conditions-for-Use-of--Open-Government-Data-PortalEN28042021.pdf |
| pcd.go.th (Pollution Control Department site footer, via an article page) | Footer: all rights reserved under the Copyright Act ("Copyright (c) 2020 by Pollution Control Department. All rights Reserved"), plus a link labelled "website terms of service: personal data protection policy" (page `https://www.pcd.go.th/laws/14769/`, not read). It states no licence for the Air4Thai data. | https://www.pcd.go.th/?p=34396 |
| air4thai.pcd.go.th and /webV2/ | A JavaScript shell with no terms, about or disclaimer text in its HTML. | https://air4thai.pcd.go.th/webV2/ |

## Not found

- Any terms of use, licence or rate-limit statement for the **live Air4Thai feed** (`getNewAQI_JSON.php`) or the **history service** (`getHistoryData.php`).
- The label "Open Data Common" on any page read. The licence text that applies to data.go.th datasets is the DGA Open Government License above; the match between that label and the licence is not confirmed.
- The PCD website terms page (`/laws/14769/`) was not read; it may add conditions for the website, not for the data feeds.
- Which licence the yearly station archive dataset names on its own data.go.th page was not re-read in this review.

## What the app may show (verdict)

- **Archive (data.go.th):** the DGA licence permits republishing and derived works with a stated source. The attribution below satisfies it.
- **Live and history feeds (Air4Thai):** no terms were found, which is not permission and not a prohibition. Nothing found forbids reuse of public air-quality readings. The pages do not state a licence.
- **Decision rule (the user's default for unclear terms):** public, **aggregates only**, with attribution. The app shows province-day means, per-day counts and pipeline reliability metrics; it never shows station ids, names, coordinates or station-hour rows. The "App mode" below is therefore the default, not a finding that the terms are cleared.

**App mode: `public-aggregates-with-attribution`** (the Air4Thai terms remain an open item; contacting the Pollution Control Department, the owner of Air4Thai, is the way to close it; a restriction found later changes `app_province_day`, for example suppressing provinces with a single station).

## Attribution wording used by the app (verbatim)

> Data: Pollution Control Department (กรมควบคุมมลพิษ), Air4Thai; yearly station archive: Pollution Control Department via data.go.th (the right to use the data is subject to the terms and conditions for DGA Open Government License). Province daily values are computed by this project from station readings; they are not official AQI and carry no warranty.
