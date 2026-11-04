# this program will run all python files: load, generate_animation and analyze survey
"""
main.py  -  run this from the project root:   python main.py
"""
from py.load_responses import load_responses, config
from py.generate_animation import generate_animation
from py.analyze_survey import analyze_survey


def main():
    resident, service_provider = load_responses()
    generate_animation(resident, service_provider, config)
    analyze_survey(resident, service_provider, config)


if __name__ == "__main__":
    main()