import discord
import requests
from get_gas_prices import get_gas_prices, get_eia_ny_weekly
#importing important libraries to make the bot send me updates
from discord.ext import tasks
import asyncio #enables bot to wait
from datetime import datetime, time
from dotenv import load_dotenv
load_dotenv()
import os
from user_manager import UserManager
import places
from web_server import keep_alive



#connecting to discord

user_mgr = UserManager()

#connecting to discord
intents = discord.Intents.default()
intents.message_content=True
client = discord.Client(intents=intents)




#function to know bot is connected to discord
@client.event
async def on_ready():
    print(f" Logged in as {client.user}")
    schedule_gas_update.start()
   # debug_clock.start()

#adding function to create a reminder/update loop
#adding function to create a reminder/update loop
@tasks.loop(hours=1) #runs every hour
async def schedule_gas_update():
    channel = client.get_channel(1395789959553749206)
    if channel:
        result = get_gas_prices("New York")
        
        #fallback if collectAPI fails
        if result.lower().startswith("error"):
            result = get_eia_ny_weekly()
        await channel.send(f"**Scheduled Gas Prices Update:**\n{result}")

   # print(f"[DEBUG] The time is now {tNow}")

@schedule_gas_update.before_loop
async def before_schedule():
    await client.wait_until_ready()

#function for the bot to "hear" the message of the users 
#params = message that the function will read
@client.event
async def on_message(message):
    #instance so that the bot doesnt talk to itself
    if message.author == client.user:
        return #returns nothing
    

    #check if the message is !setlocation
    if message.content.startswith("!setlocation"):
        parts = message.content.split(maxsplit=1)
        if len(parts) < 2:
            await message.channel.send("Please specify a state, e.g., '!setlocation New York'.")
            return
        
        state_preference = parts[1]
        user_mgr.set_user_state(message.author.id, state_preference)
        await message.channel.send(f"Location preference set to: {state_preference}")
        return

    #check if the message is !gas
    if message.content.startswith("!gas"):
        parts = message.content.split(maxsplit=1)# split into !gas and state name
        state = None
        if len(parts) > 1:
            state = parts[1]
        else:
            # Try to get from user preferences
            state = user_mgr.get_user_state(message.author.id)
            if not state:
                await message.channel.send("Please specify a state (e.g., '!gas New York') or set a default with '!setlocation <state>'.")
                return
        
        result = get_gas_prices(state)

        if result.lower().startswith("error"):
            result = get_eia_ny_weekly()


        await message.channel.send(result)

    #check if the message is !near (station prices around a zip/town)
    if message.content.startswith("!near"):
        parts = message.content.split(maxsplit=1)
        if len(parts) < 2:
            await message.channel.send("Please give a zip code or town, e.g., '!near 10001'.")
            return

        try:
            stations, _ = places.stations_for_place(parts[1], person=f"discord:{message.author.id}")
        except RuntimeError as e:
            await message.channel.send(f"Error: {e}")
            return

        best = places.cheapest(stations, "Regular")
        if not best:
            await message.channel.send(f"No regular gas prices found near {parts[1]}.")
            return

        lines = [f"⛽ **Cheapest regular near {parts[1]}:**"]
        for s in best:
            p = s["prices"]["Regular"]
            age = f" (updated {p['days_ago']}d ago)" if p["days_ago"] else ""
            if places.is_outdated(p):
                age += " ⚠️ may be outdated"
            lines.append(f"**${p['price']:.2f}** — {s['name']}, {s['address']}{age}")
        await message.channel.send("\n".join(lines))
        return

    #check if the message is !site
    if message.content.startswith("!site") or message.content.startswith("!map"):
        # In cloud, this would be your railway app URL. Locally it's localhost.
        # We can try to detect or just give a generic message for now.
        site_url = "http://localhost:5000"
        # Render gives the full URL; Railway only gives the domain
        domain = os.getenv("RAILWAY_PUBLIC_DOMAIN") or os.getenv("RAILWAY_STATIC_URL")
        if os.getenv("RENDER_EXTERNAL_URL"):
            site_url = os.getenv("RENDER_EXTERNAL_URL")
        elif domain:
            site_url = f"https://{domain}"
            
        await message.channel.send(f"🌍 **Live Dashboard & Map**:\n{site_url}")



#bot token
token = os.getenv("DISCORD_BOT_TOKEN")
print("DISCORD TOKEN LOADED:", "yes" if token else "missing")
if token:
    keep_alive() # Start the web server
    client.run(token)
else:
    # No Discord token yet, so just run the web app
    from web_server import run
    run()
