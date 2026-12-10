import json
import urllib.parse
import urllib.request


term = "true crime"

query = urllib.parse.urlencode({"term": term, "entity": "podcast", "limit": 10})
url = "https://itunes.apple.com/search?" + query

with urllib.request.urlopen(url, timeout=30) as response:
    data = json.load(response)

print("검색어:", term)
print("찾은 채널 수:", data["resultCount"])
for show in data["results"]:
    print(show["trackId"], show.get("trackCount"), show["trackName"])
