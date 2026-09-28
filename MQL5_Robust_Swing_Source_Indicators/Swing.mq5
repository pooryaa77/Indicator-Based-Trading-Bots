#property indicator_separate_window
#property indicator_buffers 5
#property indicator_plots 1

#property indicator_type1 DRAW_COLOR_LINE
#property indicator_style1 STYLE_SOLID
#property indicator_color1 clrYellow,clrCoral
#property indicator_width1 2

#property indicator_level1 60.0
#property indicator_level2 40.0
#property indicator_levelcolor clrSilver
#property indicator_levelstyle STYLE_DASHDOTDOT
#property indicator_levelwidth 1

#property copyright "© FARID HELALAT"
#property link "t.me/faridhelalat"
#property version "4.0"

double b0[],b1[],b2[],b3[],b4[];

int OnInit()
  {
   SetIndexBuffer(0,b0,INDICATOR_DATA);
   SetIndexBuffer(1,b1,INDICATOR_COLOR_INDEX);
   SetIndexBuffer(2,b2,INDICATOR_CALCULATIONS);
   SetIndexBuffer(3,b3,INDICATOR_CALCULATIONS);
   SetIndexBuffer(4,b4,INDICATOR_CALCULATIONS);

   ArraySetAsSeries(b0,false);
   ArraySetAsSeries(b1,false);
   ArraySetAsSeries(b2,false);
   ArraySetAsSeries(b3,false);
   ArraySetAsSeries(b4,false);

   PlotIndexSetInteger(0,PLOT_DRAW_BEGIN,20);
   PlotIndexSetInteger(0,PLOT_SHOW_DATA,false);
   IndicatorSetString(INDICATOR_SHORTNAME,"Swing");
   IndicatorSetInteger(INDICATOR_DIGITS,2);

   return(INIT_SUCCEEDED);
  }

int OnCalculate(const int rates_total,
                const int prev_calculated,
                const datetime &itime[],
                const double &open[],
                const double &ihigh[],
                const double &ilow[],
                const double &iclose[],
                const long &tick_volume[],
                const long &volume[],
                const int &spread[])
  {
   if(rates_total<21)
      return(0);

   ArraySetAsSeries(itime,false);
   ArraySetAsSeries(iclose,false);

   int q;
   if(prev_calculated==0 || prev_calculated>rates_total)
     {
      ArrayInitialize(b0,EMPTY_VALUE);
      ArrayInitialize(b1,1.0);
      ArrayInitialize(b2,0.0);
      ArrayInitialize(b3,0.0);
      ArrayInitialize(b4,0.0);

      double x=0.0,y=0.0;
      for(int i=1;i<=14;i++)
        {
         double d=iclose[i]-iclose[i-1];
         if(d>0.0)
            x+=d;
         else
            y-=d;
        }

      b3[14]=x/14.0;
      b4[14]=y/14.0;
      b2[14]=(b4[14]!=0.0 ? 100.0-100.0/(1.0+b3[14]/b4[14]) : (b3[14]!=0.0 ? 100.0 : 50.0));

      for(int i=15;i<rates_total;i++)
        {
         double d=iclose[i]-iclose[i-1];
         b3[i]=(b3[i-1]*13.0+(d>0.0 ? d : 0.0))/14.0;
         b4[i]=(b4[i-1]*13.0+(d<0.0 ? -d : 0.0))/14.0;
         b2[i]=(b4[i]!=0.0 ? 100.0-100.0/(1.0+b3[i]/b4[i]) : (b3[i]!=0.0 ? 100.0 : 50.0));
        }

      b0[16]=b2[16];
      q=17;
     }
   else
     {
      q=prev_calculated-1;
      if(q<15)
         q=15;

      for(int i=q;i<rates_total;i++)
        {
         double d=iclose[i]-iclose[i-1];
         b3[i]=(b3[i-1]*13.0+(d>0.0 ? d : 0.0))/14.0;
         b4[i]=(b4[i-1]*13.0+(d<0.0 ? -d : 0.0))/14.0;
         b2[i]=(b4[i]!=0.0 ? 100.0-100.0/(1.0+b3[i]/b4[i]) : (b3[i]!=0.0 ? 100.0 : 50.0));
        }

      if(q<17)
         q=17;
     }

   for(int i=q;i<rates_total;i++)
     {
      double n=MathAbs(b2[i]-b2[i-1])+MathAbs(b2[i-1]-b2[i-2])+MathAbs(b2[i-2]-b2[i-3]);
      double e=(n!=0.0 ? MathAbs(b2[i]-b2[i-3])/n : 0.0);
      double k=e*0.7777777777777778+0.2222222222222222;
      b0[i]=b0[i-1]+k*k*(b2[i]-b0[i-1]);
      b1[i]=1.0;
     }

   b1[rates_total-1]=(TimeCurrent()-itime[rates_total-1]>(double)PeriodSeconds(_Period)*0.95 ? 1.0 : 0.0);

   return(rates_total);
  }
