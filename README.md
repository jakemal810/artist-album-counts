# Artist album counts

Every artist's studio albums, by their number on Apple Music, in small files an app can read in a fraction of a second.

The data is [MusicBrainz](https://musicbrainz.org)'s core data, which is [in the public domain (CC0)](https://musicbrainz.org/doc/About/Data_License). `build.py` makes the files from MusicBrainz's own export. Corrections belong [on MusicBrainz](https://musicbrainz.org/doc/How_to_Contribute), and show up here after the next export.

## Reading it

An artist is in `a/<number % 8192>.json`:

    https://jakemal810.github.io/artist-album-counts/a/2155.json

Each file is an object, by the artist's number on Apple Music:

    "657515": {
      "id": "the artist's MusicBrainz ID",
      "name": "Radiohead",
      "albums": [["release group ID", "OK Computer", "1997-05-21"], …]
    }

With more than 150 albums, `albums` is missing there and the artist has a file to themselves: `b/<number>.json`.

Artists that no Apple Music number leads to are in `n/<place>.json`, by name. `key` and `place` in `build.py` say how a name is written and which file it's in. Artists can share a name, so check that one of their albums is the one you mean.

An album can have two more items: a note that tells it from another with the same title, and, when it isn't by this artist alone, everyone who made it as `[MusicBrainz ID, name, Apple Music number or 0]`.

An album counts when it's a plain album (not live, a compilation, a remix and so on), has a release date, and isn't only a bootleg, a promo or cancelled. Albums that aren't out yet are included, with their dates.

`status.json` says which export the files came from.

## Making it

    python3 build.py out

This streams about 3 GB from MusicBrainz and needs `curl`, `tar` and `xz`.
