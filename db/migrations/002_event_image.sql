-- Изображение события (афиша) для ленты на сайте.
ALTER TABLE events ADD COLUMN IF NOT EXISTS image_url TEXT;
