-- Normalized schema for the Spotify/YouTube source CSV.
-- Data profiling found six (Artist, Album) pairs with more than one Album_type.
-- Therefore Album_type is stored on tracks (the source-row fact), not albums.
-- Candidate track key: (Artist, Album, Track), with zero duplicates in the supplied CSV.
SET ROLE music_owner;

CREATE TABLE music.artists (
    artist_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    artist_name TEXT NOT NULL UNIQUE
);
COMMENT ON TABLE music.artists IS
    'Distinct Artist strings from the CSV. Multi-artist strings remain intact.';

CREATE TABLE music.albums (
    album_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    artist_id BIGINT NOT NULL REFERENCES music.artists (artist_id),
    album_name TEXT NOT NULL,
    CONSTRAINT uq_albums_artist_name UNIQUE (artist_id, album_name),
    CONSTRAINT uq_albums_album_artist UNIQUE (album_id, artist_id)
);
COMMENT ON TABLE music.albums IS
    'Album title associated with its source Artist string. Album_type is not stored here because the source has six artist/album pairs with conflicting types.';

CREATE TABLE music.tracks (
    track_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    artist_id BIGINT NOT NULL REFERENCES music.artists (artist_id),
    album_id BIGINT NOT NULL,
    track_name TEXT NOT NULL,
    album_type TEXT NOT NULL,
    danceability NUMERIC NOT NULL,
    energy NUMERIC NOT NULL,
    loudness NUMERIC NOT NULL,
    speechiness NUMERIC NOT NULL,
    acousticness NUMERIC NOT NULL,
    instrumentalness NUMERIC NOT NULL,
    liveness NUMERIC NOT NULL,
    valence NUMERIC NOT NULL,
    tempo NUMERIC NOT NULL,
    duration_min NUMERIC NOT NULL,
    energy_liveness NUMERIC,
    spotify_streams BIGINT NOT NULL,
    most_played_on TEXT NOT NULL,
    CONSTRAINT fk_tracks_album_artist FOREIGN KEY (album_id, artist_id)
        REFERENCES music.albums (album_id, artist_id),
    CONSTRAINT uq_tracks_artist_album_name UNIQUE (artist_id, album_id, track_name),
    CONSTRAINT ck_tracks_spotify_streams_nonnegative CHECK (spotify_streams >= 0)
);
COMMENT ON TABLE music.tracks IS
    'One source track per Artist + Album + Track. Source Album_type is retained per track because six artist/album pairs have conflicting values.';
COMMENT ON COLUMN music.tracks.energy_liveness IS
    'Imported source value. Two source rows are blank and represented as SQL NULL. Never recalculated.';
COMMENT ON COLUMN music.tracks.spotify_streams IS
    'Source CSV Stream value, stored as a BIGINT count.';
COMMENT ON COLUMN music.tracks.most_played_on IS
    'Source CSV most_playedon value, retained as text.';

CREATE TABLE music.youtube_videos (
    video_observation_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    track_id BIGINT NOT NULL REFERENCES music.tracks (track_id) ON DELETE CASCADE,
    video_title TEXT,
    channel_name TEXT,
    views BIGINT,
    likes BIGINT,
    comments BIGINT,
    is_licensed BOOLEAN,
    is_official_video BOOLEAN,
    source_file TEXT NOT NULL,
    source_row_number BIGINT NOT NULL,
    CONSTRAINT ck_youtube_views_nonnegative CHECK (views IS NULL OR views >= 0),
    CONSTRAINT ck_youtube_likes_nonnegative CHECK (likes IS NULL OR likes >= 0),
    CONSTRAINT ck_youtube_comments_nonnegative CHECK (comments IS NULL OR comments >= 0),
    CONSTRAINT uq_youtube_source_row UNIQUE (source_file, source_row_number)
);
COMMENT ON TABLE music.youtube_videos IS
    'YouTube video observations from source rows. The source contains no stable YouTube video ID; video_observation_id is a surrogate, not an external ID.';
COMMENT ON COLUMN music.youtube_videos.video_title IS
    'Source Title field. Retained as TEXT even when it contains only digits.';
COMMENT ON COLUMN music.youtube_videos.channel_name IS
    'Source Channel field. Retained as TEXT even when it contains only digits.';
COMMENT ON COLUMN music.youtube_videos.source_row_number IS
    'One-based logical data-record number in source_file; header is not counted.';

CREATE INDEX ix_albums_artist_id ON music.albums (artist_id);
CREATE INDEX ix_tracks_artist_id ON music.tracks (artist_id);
CREATE INDEX ix_tracks_album_id ON music.tracks (album_id);
CREATE INDEX ix_youtube_videos_track_id ON music.youtube_videos (track_id);
CREATE INDEX ix_youtube_videos_channel_name ON music.youtube_videos (channel_name);

RESET ROLE;
