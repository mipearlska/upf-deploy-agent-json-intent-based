from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

load_dotenv()

#from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI

llm = ChatOpenAI(
    temperature=0,
    max_tokens= None,
    reasoning_effort= None,
)