# Copyright (c) 2025 AnonymousX1025
# Licensed under the MIT License.
# This file is part of AnonXMusic


import asyncio
import os
import time

from pyrogram import types

from anony import config, logger
from anony.helpers import Media, buttons, utils


class Telegram:
    def __init__(self):
        self.active = []
        self.events = {}
        self.last_edit = {}
        self.active_tasks = {}
        self.sleep = 5

    def get_media(self, msg: types.Message) -> bool:
        return any([msg.video, msg.audio, msg.document, msg.voice])

    async def cancel(self, query: types.CallbackQuery):
        event = self.events.get(query.message.id)
        task = self.active_tasks.pop(query.message.id, None)
        if event:
            event.set()

        if task and not task.done():
            task.cancel()
        if event or task:
            await query.edit_message_text(
                query.lang["dl_cancel"].format(query.from_user.mention)
            )
        else:
            await query.answer(query.lang["dl_not_found"], show_alert=True)

    async def download(self, msg: types.Message, sent: types.Message) -> Media | None:
        msg_id = sent.id
        media = msg.audio or msg.voice or msg.video or msg.document

        file_id = media.file_unique_id
        file_name = getattr(media, "file_name", None) or ""
        mime_type = getattr(media, "mime_type", None) or ""
        file_size = getattr(media, "file_size", 0) or 0
        file_title = getattr(media, "title", None) or "Telegram File"
        duration = getattr(media, "duration", 0) or 0
        video = mime_type.startswith("video/")

        file_ext = os.path.splitext(file_name)[1].lstrip(".")
        if not file_ext:
            file_ext = "ogg" if msg.voice else "mp4" if video else "mp3"
        file_path = f"downloads/{file_id}.{file_ext}"

        if duration > config.DURATION_LIMIT:
            await sent.edit_text(
                sent.lang["play_duration_limit"].format(config.DURATION_LIMIT // 60)
            )
            return sent.stop_propagation()

        if file_size > 200 * 1024 * 1024:
            await sent.edit_text(sent.lang["dl_limit"])
            return sent.stop_propagation()

        if not os.path.exists(file_path):
            if file_id in self.active:
                await sent.edit_text(sent.lang["dl_active"])
                return sent.stop_propagation()

            self.active.append(file_id)
            event = asyncio.Event()
            self.events[msg_id] = event
            self.last_edit[msg_id] = 0
            start_time = time.time()

            async def progress(current, total):
                if event.is_set() or not current or not total:
                    return

                now = time.time()
                if now - self.last_edit.get(msg_id, 0) < self.sleep:
                    return

                self.last_edit[msg_id] = now
                percent = current * 100 / total
                speed = current / ((now - start_time) or 1e-6)
                eta = utils.format_eta(int((total - current) / speed))
                text = sent.lang["dl_progress"].format(
                    utils.format_size(current),
                    utils.format_size(total),
                    percent,
                    utils.format_size(speed),
                    eta,
                )

                try:
                    await sent.edit_text(
                        text, reply_markup=buttons.cancel_dl(sent.lang["cancel"])
                    )
                except Exception:
                    pass

            try:
                task = asyncio.create_task(
                    msg.download(file_name=file_path, progress=progress)
                )
                self.active_tasks[msg_id] = task
                try:
                    result = await task
                except Exception as ex:
                    logger.warning("Telegram download failed: %s", ex)
                    result = None

                complete = bool(result) and os.path.exists(file_path)
                if complete and file_size:
                    complete = os.path.getsize(file_path) == file_size

                if not complete:
                    if os.path.exists(file_path):
                        os.remove(file_path)
                    await sent.edit_text("Download failed, please try again.")
                    return sent.stop_propagation()

                await sent.edit_text(
                    sent.lang["dl_complete"].format(round(time.time() - start_time, 2))
                )
            except asyncio.CancelledError:
                return sent.stop_propagation()
            finally:
                self.events.pop(msg_id, None)
                self.last_edit.pop(msg_id, None)
                self.active_tasks.pop(msg_id, None)
                self.active.remove(file_id)

        time_format = "%H:%M:%S" if duration >= 3600 else "%M:%S"
        return Media(
            id=file_id,
            duration=time.strftime(time_format, time.gmtime(duration)),
            duration_sec=duration,
            file_path=file_path,
            message_id=msg_id,
            url=msg.link,
            title=file_title[:25],
            video=video,
        )

    async def process_m3u8(self, url: str, msg_id: int, video: bool) -> Media:
        return Media(
            id=str(msg_id),
            file_path=url,
            message_id=msg_id,
            url=url,
            title="M3U8 Stream",
            video=video,
        )
