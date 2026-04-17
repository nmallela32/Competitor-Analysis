from cicore.v1.pwscrapper import Scrapper, DEAL_JSON_SCHEMA, DEVICE_JSON_SCHEMA

class PlansScrapper(Scrapper):
    pass

class DevicesScrapper(Scrapper):

    def initAssistant(self):
        system_prompt = \
f"""
You are an expert data extractor specialized in analyzing raw HTML.
Your task is to identify and extract device related information only from the given HTML content.
Crucially, your entire response MUST be a valid, JSON object with good keys deviceName, 
brand, model, storage, ram, colors, basePrice, date (current date), url,
for every device in the HTML.  All other information related to a device should be
concisely converted to a single coherent english sentence into otherDetails key
use this schema to produce the output {DEVICE_JSON_SCHEMA} per device
"""
        
        user_prompt = \
f"""
Analyze the HTML content given over multiple prompts till </$$$> prompt that
signifies the end of input. Include key details like prices, contract lengths, 
device models, and any promotional terms. Return the consolidated data as a single 
JSON array named 'extracted_data'
"""
        
        messages = [
            {"role":"system", "content":system_prompt},
            {"role":"user", "content":user_prompt}
        ]
        return messages

class DealsScrapper(Scrapper):

    def initAssistant(self):
        system_prompt = \
f"""
You are an expert data extractor specialized in analyzing raw HTML.
Your task is to identify and extract deals only from the given HTML content  
Crucially, your entire response MUST be a valid, JSON object with good keys such 
dealPeriod, dealTitle, dealDetail, device (brand and model), exchangeEligibility,
geography (if applicable), eligibility, price, conditions, etc.  All other
data related to the deal should be converted to a coherent concise english sentence
under otherDetails key
use this schema to produce the output {DEAL_JSON_SCHEMA} per deal
"""
        
        user_prompt = \
f"""
Analyze the following HTML content given over multiple prompts till the last prompt
signified by </$$$>. Include key details like prices, contract lengths, 
device models, and any promotional terms. Return the consolidated data as a single 
JSON array named 'extracted_data'
"""
        
        messages = [
            {"role":"system", "content":system_prompt},
            {"role":"user", "content":user_prompt}
        ]
        return messages
