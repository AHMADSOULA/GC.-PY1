async def main():
    global db, _BOT_LOOP
    Config.ensure_dirs()
    _BOT_LOOP = asyncio.get_running_loop()
    db = Database(Config.DB_PATH)
    await db.recover_stuck_tasks()
    start_health_server()
    await client.start(bot_token=Config.BOT_TOKEN)
    logger.info("✅ Bot online")
    workers = [asyncio.create_task(worker())]
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try: loop.add_signal_handler(sig, stop_event.set)
        except: pass
    run_task = asyncio.create_task(client.run_until_disconnected())
    stop_task = asyncio.create_task(stop_event.wait())
    try: await asyncio.wait({run_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for w in workers: w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        try: await client.disconnect()
        except: pass

if name == "main":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
    except Exception: traceback.print_exc()